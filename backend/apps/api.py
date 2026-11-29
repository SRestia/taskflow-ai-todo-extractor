from datetime import date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from apps.accounts.models import ImportantSender, UserTimePreference
from apps.accounts.serializers import ImportantSenderSerializer
from apps.audit.models import AuditEvent
from apps.accounts.services import get_planning_timezone
from apps.timezones import rest_boundary
from apps.inbox.models import ProcessingStatus, RawItem
from apps.inbox.schemas import EventEnvelope
from apps.inbox.serializers import MockEventEnvelopeSerializer, TextImportSerializer
from apps.inbox.services.attachments import sniff_mime, store_attachment
from apps.inbox.services.ingest import ingest_event
from apps.inbox.services.recovery import retry_import
from apps.inbox.services.status import import_detail, import_summary
from apps.integrations.models import ConnectionIdentity, ConnectionMode, ConnectionStatus, Provider, SourceConnection, SyncRun, SyncRunStatus
from apps.integrations.providers.mock import build_mock_event
from apps.integrations.serializers import SourceConnectionSerializer
from apps.integrations.services import ensure_user_connections, get_manual_connection
from apps.work.services.ownership import lock_user_tasks
from apps.work.models import CalendarEvent, DuplicateCandidate, ProtectedTimeRule, Task, TimeBlock
from apps.work.serializers import (
    CalendarEventSerializer,
    ProtectedTimeRuleSerializer,
    TaskCreateSerializer,
    TaskPatchSerializer,
    TaskSerializer,
    TimeBlockSerializer,
)
from apps.work.services.protected_time import refresh_user_rest_conflicts
from apps.work.services.duplicates import resolve_duplicate
from apps.work.services.important import important_sender_patterns, match_important_sender, task_sender_values
from apps.work.services.priority import priority_context, serialized_priority
from apps.work.services.deletion import delete_task, deleted_tasks, restore_deleted_task, undo_task_deletion


def requested_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ValidationError({"timezone": "Choose a valid time zone such as Australia/Sydney."})


class TimePreferenceView(APIView):
    def get(self, request):
        user = request.user
        preference = UserTimePreference.objects.filter(user=user).first()
        return Response({
            "timezone": preference.timezone if preference else get_planning_timezone(user),
            "configured": preference is not None,
            "auto_timezone": preference.auto_timezone if preference else False,
            "rest_schedule_review_required": preference.rest_schedule_review_required if preference else False,
        })

    @transaction.atomic
    def put(self, request):
        user = request.user
        zone_name = request.data.get("timezone")
        auto_timezone = request.data.get("auto_timezone", False)
        if not isinstance(zone_name, str) or len(zone_name) > 64:
            raise ValidationError({"timezone": "Choose a valid IANA time zone."})
        if not isinstance(auto_timezone, bool):
            raise ValidationError({"auto_timezone": "Choose true or false."})
        requested_zone(zone_name)
        lock_user_tasks(user.id)
        old_zone = get_planning_timezone(user)
        reset_rest = old_zone != zone_name
        if reset_rest:
            ProtectedTimeRule.objects.filter(user=user, archived_at__isnull=True).update(
                enabled=False, archived_at=timezone.now()
            )
        preference_defaults = {"timezone": zone_name, "auto_timezone": auto_timezone}
        if reset_rest:
            preference_defaults["rest_schedule_review_required"] = True
        preference, _ = UserTimePreference.objects.update_or_create(
            user=user,
            defaults=preference_defaults,
        )
        if reset_rest:
            refresh_user_rest_conflicts(user)
        return Response({
            "timezone": zone_name,
            "configured": True,
            "auto_timezone": auto_timezone,
            "rest_schedule_reset": reset_rest,
            "rest_schedule_review_required": preference.rest_schedule_review_required,
        })

    def patch(self, request):
        if request.data.get("acknowledge_rest_schedule") is not True:
            raise ValidationError({"acknowledge_rest_schedule": "Choose true to dismiss the reminder."})
        user = request.user
        preference = UserTimePreference.objects.filter(user=user).first()
        if preference is None:
            raise ValidationError({"timezone": "Choose a time zone before dismissing this reminder."})
        preference.rest_schedule_review_required = False
        preference.save(update_fields=["rest_schedule_review_required", "updated_at"])
        return Response({
            "timezone": preference.timezone,
            "configured": True,
            "auto_timezone": preference.auto_timezone,
            "rest_schedule_review_required": False,
        })


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return Response(
        {
            "status": "ok",
            "database": "ok",
            "redis_url_configured": bool(settings.CELERY_BROKER_URL),
            "celery": {"broker_configured": bool(settings.CELERY_BROKER_URL)},
            "time": timezone.now().isoformat(),
        }
    )


class TaskListView(APIView):
    def get(self, request):
        user = request.user
        queryset = Task.objects.filter(user=user).prefetch_related("evidence__raw_item__connection", "time_blocks").order_by("-created_at")
        if status_filter := request.query_params.get("status"):
            queryset = queryset.filter(status=status_filter)
        if source := request.query_params.get("source"):
            queryset = queryset.filter(evidence__raw_item__connection__provider=source)
        if (starred := request.query_params.get("is_starred")) is not None:
            if starred not in {"true", "false"}:
                raise ValidationError({"is_starred": "Choose true or false."})
            queryset = queryset.filter(is_starred=starred == "true")
            if starred == "true":
                queryset = queryset.exclude(status="dismissed").filter(merged_into__isnull=True)
        context = priority_context(user)
        tasks = list(queryset.distinct())
        if priority := request.query_params.get("priority"):
            tasks = [task for task in tasks if serialized_priority(task, context) == priority]
        return Response(TaskSerializer(tasks, many=True, context=context).data)

    def post(self, request):
        serializer = TaskCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        task = serializer.save(user=request.user)
        return Response(TaskSerializer(task).data, status=status.HTTP_201_CREATED)


class TodayTaskListView(APIView):
    def get(self, request):
        user = request.user
        local_zone = requested_zone(request.query_params.get("timezone") or get_planning_timezone(user))
        local_date = self.get_requested_date(request, local_zone)
        start_at = rest_boundary(datetime.combine(local_date, time.min), local_zone, end=False)
        end_at = rest_boundary(datetime.combine(local_date + timedelta(days=1), time.min), local_zone, end=False)
        now = timezone.now()
        current_local_date = timezone.localtime(now, local_zone).date()
        overdue_cutoff = self.get_overdue_cutoff(local_date, current_local_date, now, start_at, end_at)

        scheduled_blocks = (
            TimeBlock.objects.filter(
                user=user,
                task__user=user,
                starts_at__lt=end_at,
                ends_at__gt=start_at,
                task__status__in=["todo", "needs_review", "completed"],
            )
            .select_related("task")
            .prefetch_related("task__evidence__raw_item__connection", "task__time_blocks")
            .order_by("starts_at", "ends_at")
        )
        scheduled_task_ids = [block.task_id for block in scheduled_blocks]
        base_tasks = Task.objects.filter(user=user).prefetch_related("evidence__raw_item__connection", "time_blocks")

        overdue_tasks = (
            base_tasks.filter(status="todo", due_at__gte=start_at, due_at__lt=overdue_cutoff)
            .exclude(id__in=scheduled_task_ids)
            .order_by("due_at", "-created_at")
        )
        needs_review_tasks = (
            base_tasks.filter(status="needs_review")
            .filter(
                Q(due_at__gte=start_at, due_at__lt=end_at)
                | Q(due_date=local_date)
                | Q(due_at__isnull=True, due_date__isnull=True, time_blocks__isnull=True, created_at__gte=start_at, created_at__lt=end_at)
            )
            .exclude(id__in=scheduled_task_ids)
            .order_by("due_at", "-created_at")
        )
        due_today_tasks = (
            base_tasks.filter(status="todo")
            .filter(Q(due_at__gte=overdue_cutoff, due_at__lt=end_at) | Q(due_date=local_date))
            .exclude(id__in=scheduled_task_ids)
            .order_by("due_at", "-created_at")
        )
        floating_tasks = (
            base_tasks.filter(status="todo", due_at__isnull=True, due_date__isnull=True, time_blocks__isnull=True, created_at__gte=start_at, created_at__lt=end_at)
            .exclude(id__in=scheduled_task_ids)
            .order_by("-created_at")
        )
        completed_tasks = (
            base_tasks.filter(status="completed")
            .filter(
                Q(due_at__gte=start_at, due_at__lt=end_at)
                | Q(due_date=local_date)
                | Q(due_at__isnull=True, due_date__isnull=True, time_blocks__isnull=True, created_at__gte=start_at, created_at__lt=end_at)
            )
            .exclude(id__in=scheduled_task_ids)
            .order_by("due_at", "-created_at")
        )

        context = priority_context(user, now)
        return Response(
            {
                "date": local_date.isoformat(),
                "timezone": str(local_zone),
                "scheduled": TimeBlockSerializer(scheduled_blocks, many=True, context=context).data,
                "unscheduled": TaskSerializer(list(due_today_tasks) + list(floating_tasks), many=True, context=context).data,
                "overdue": TaskSerializer(overdue_tasks, many=True, context=context).data,
                "needs_review": TaskSerializer(needs_review_tasks, many=True, context=context).data,
                "completed": TaskSerializer(completed_tasks, many=True, context=context).data,
            }
        )

    def get_requested_date(self, request, local_zone):
        requested_date = request.query_params.get("date")
        if requested_date:
            try:
                return date.fromisoformat(requested_date)
            except ValueError:
                raise ValidationError({"date": "Use YYYY-MM-DD."})
        return timezone.localtime(timezone.now(), local_zone).date()

    def get_overdue_cutoff(self, local_date, current_local_date, now, start_at, end_at):
        if local_date < current_local_date:
            return end_at
        if local_date == current_local_date:
            return min(now, end_at)
        return start_at


class TextImportView(APIView):
    provider_by_source_type = {
        "email": Provider.GMAIL,
        "chat": Provider.SLACK,
        "meeting": Provider.TEAMS,
        "gmail": Provider.GMAIL,
        "outlook": Provider.OUTLOOK,
        "teams": Provider.TEAMS,
        "slack": Provider.SLACK,
    }

    def post(self, request):
        serializer = TextImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user
        provider = self.provider_by_source_type[data["source_type"]]
        connection_obj = get_manual_connection(user, provider)
        event_id = f"manual-{provider}-{data.get('request_id') or uuid4()}"
        occurred_at = data.get("occurred_at") or timezone.now()
        subject = data.get("subject") or self.build_subject(data["content"])

        envelope = EventEnvelope(
            event_id=event_id,
            provider=provider,
            connection_id=connection_obj.id,
            event_type="manual_text",
            external_id=event_id,
            conversation_id=f"manual-{provider}",
            occurred_at=occurred_at,
            author=data.get("author") or {"name": "Manual import"},
            recipients=[],
            subject=subject,
            text=data["content"],
            attachments=[],
            permalink="",
            raw_payload={"source": "manual_text_import", "source_type": data["source_type"], "content_format": data["content_format"]},
        )
        raw_item, created = ingest_event(envelope, user_id=user.id)
        # ingest_event returns an existing request ID unchanged, so a reused ID is caught here.
        if raw_item.text != data["content"] or raw_item.subject != subject or raw_item.raw_payload.get("content_format", "text") != data["content_format"]:
            return Response({"detail": "This request ID was already used for different content."}, status=409)
        raw_item.refresh_from_db()
        return Response(
            {**import_detail(raw_item), "created": created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def build_subject(self, content: str) -> str:
        first_line = next((line.strip() for line in content.splitlines() if line.strip()), "")
        return first_line[:120] or "Manual text import"


class FileImportView(APIView):
    """One PDF or image uploaded as a manual source; ingested through EventEnvelope."""

    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        user = request.user
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "Choose a PDF or image file to import."})
        if upload.size > settings.ATTACHMENT_MAX_BYTES:
            raise ValidationError({"file": "This file is too large."})
        subject = (request.data.get("subject") or "").strip()[:255]
        content = (request.data.get("content") or "").strip()
        if len(content) > 100000:
            raise ValidationError({"content": "Content is too long."})

        data = upload.read()
        mime = sniff_mime(data)
        if mime is None:
            raise ValidationError({"file": "Choose a PDF, PNG, JPEG, GIF or WebP file."})
        stored = store_attachment(user_id=user.id, data=data, mime_type=mime)
        if stored is None:
            raise ValidationError({"file": "Choose a PDF, PNG, JPEG, GIF or WebP file."})

        connection_obj = get_manual_connection(user, Provider.GMAIL)
        event_id = f"manual-file-{uuid4()}"
        subject = subject or upload.name[:120] or "File import"
        envelope = EventEnvelope(
            event_id=event_id,
            provider=Provider.GMAIL,
            connection_id=connection_obj.id,
            event_type="manual_text",
            external_id=event_id,
            conversation_id="manual-file",
            occurred_at=timezone.now(),
            author={"name": "Manual import"},
            recipients=[],
            subject=subject,
            text=content,
            attachments=[{"external_id": "", "filename": upload.name[:255], **stored, "metadata": {}}],
            permalink="",
            raw_payload={"source": "manual_file_import", "content_format": "text"},
        )
        raw_item, created = ingest_event(envelope, user_id=user.id)
        raw_item.refresh_from_db()
        return Response(
            {**import_detail(raw_item), "created": created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ImportDetailView(APIView):
    def get(self, request, pk: int):
        raw_item = get_object_or_404(
            RawItem.objects.select_related("connection")
            .prefetch_related("task_evidence__task__evidence__raw_item__connection"),
            pk=pk, connection__user=request.user,
        )
        return Response(import_detail(raw_item))


class ImportListView(APIView):
    def get(self, request):
        items = RawItem.objects.filter(connection__user=request.user).order_by("-received_at", "-id")[:50]
        return Response([import_summary(item) for item in items])


class ImportRetryView(APIView):
    def post(self, request, pk):
        get_object_or_404(RawItem, pk=pk, connection__user=request.user)
        item = retry_import(pk, user_id=request.user.id)
        return Response(import_detail(item))


class TaskDetailView(APIView):
    def get_object(self, request, pk: int) -> Task:
        return get_object_or_404(Task.objects.prefetch_related("evidence__raw_item__connection"), pk=pk, user=request.user)

    def get(self, request, pk: int):
        return Response(TaskSerializer(self.get_object(request, pk)).data)

    def patch(self, request, pk: int):
        task = self.get_object(request, pk)
        serializer = TaskPatchSerializer(task, data=request.data, partial=True, context={"request": request})
        serializer.is_valid(raise_exception=True)
        task = serializer.save()
        return Response(TaskSerializer(task).data)


class TaskDeleteView(APIView):
    def post(self, request, pk: int):
        task, receipt = delete_task(task_id=pk, user_id=request.user.id)
        return Response({"task": TaskSerializer(task).data, "undo_token": receipt})


class TaskUndoDeleteView(APIView):
    def post(self, request, pk: int):
        task = undo_task_deletion(task_id=pk, user_id=request.user.id, receipt=request.data.get("undo_token"))
        return Response(TaskSerializer(task).data)


class TaskBinView(APIView):
    """Tasks the user deleted that can still be restored, newest first."""

    def get(self, request):
        rows = deleted_tasks(request.user.id)
        data = TaskSerializer([task for task, _ in rows], many=True, context={"request": request}).data
        return Response([{**item, "deleted_at": deleted_at} for item, (_, deleted_at) in zip(data, rows)])


class TaskRestoreView(APIView):
    def post(self, request, pk: int):
        return Response(TaskSerializer(restore_deleted_task(task_id=pk, user_id=request.user.id)).data)


class TaskAcknowledgeReviewView(APIView):
    """Keep a task as it is although a reminder (rest time, recurring or updated invite) still applies."""

    def post(self, request, pk: int):
        from apps.work.services.ownership import lock_user_tasks
        from apps.work.services.review import ACKNOWLEDGEABLE_REASONS, schedule_key

        with transaction.atomic():
            lock_user_tasks(request.user.id)
            task = get_object_or_404(Task.objects.select_for_update(), pk=pk, user=request.user, merged_into__isnull=True)
            accepted = [reason for reason in task.review_reasons if reason in ACKNOWLEDGEABLE_REASONS]
            if not accepted:
                raise ValidationError({"review_reasons": "This task has no reminder that can be accepted; confirm its time instead."})
            task.review_reasons = [reason for reason in task.review_reasons if reason not in ACKNOWLEDGEABLE_REASONS]
            previous = (task.review_acknowledgement or {}).get("reasons", [])
            task.review_acknowledgement = {"reasons": sorted({*previous, *accepted}), "schedule": schedule_key(task), "at": timezone.now().isoformat()}
            if task.status == "needs_review" and not task.review_reasons:
                task.status = "todo"
            task.user_modified = True
            task.save(update_fields=["review_reasons", "review_acknowledgement", "status", "user_modified", "updated_at"])
            AuditEvent.objects.create(user=request.user, action="task_review_acknowledged", entity_type="task", entity_id=str(task.id),
                                      metadata={"reasons": accepted})
        task = Task.objects.prefetch_related("evidence__raw_item__connection").get(pk=task.pk)
        return Response(TaskSerializer(task).data)


class DuplicateCandidateResolveView(APIView):
    def post(self, request, pk: int):
        action = request.data.get("action")
        if action not in {"merge", "keep_both", "use_as_update"}:
            raise ValidationError({"action": "Choose merge, keep_both, or use_as_update."})
        match = get_object_or_404(
            DuplicateCandidate.objects.select_related("task", "candidate_task"), pk=pk,
            user=request.user, task__user=request.user, candidate_task__user=request.user,
        )
        target = resolve_duplicate(match, action, user_id=request.user.id, target_task_id=request.data.get("target_task_id"))
        target.refresh_from_db()
        return Response({"resolution": action, "target_task": TaskSerializer(target).data})


class CalendarView(APIView):
    def get(self, request):
        user = request.user
        local_zone = requested_zone(request.query_params.get("timezone") or get_planning_timezone(user))
        start = request.query_params.get("start")
        end = request.query_params.get("end")
        now = timezone.now()
        try:
            start_at = timezone.datetime.fromisoformat(start.replace("Z", "+00:00")) if start else now - timedelta(days=7)
            end_at = timezone.datetime.fromisoformat(end.replace("Z", "+00:00")) if end else now + timedelta(days=14)
        except ValueError:
            raise ValidationError({"range": "Use ISO timestamps with UTC offsets."})
        if start_at.tzinfo is None or end_at.tzinfo is None or end_at <= start_at:
            raise ValidationError({"range": "Provide an increasing range with explicit UTC offsets."})
        start_date = timezone.localtime(start_at, local_zone).date()
        local_end = timezone.localtime(end_at, local_zone)
        end_date = local_end.date() + (timedelta(days=1) if local_end.time() != time.min else timedelta())
        context = priority_context(user, now)
        events = CalendarEvent.objects.filter(user=user, starts_at__lt=end_at, ends_at__gt=start_at).filter(
            Q(source_connection__isnull=True) | Q(source_connection__user=user)
        ).select_related("source_connection")
        blocks = (
            TimeBlock.objects.filter(user=user, task__user=user, starts_at__lt=end_at, ends_at__gt=start_at)
            .exclude(task__status="dismissed")
            .select_related("task")
            .prefetch_related("task__evidence__raw_item__connection", "task__time_blocks")
        )
        block_task_ids = list(blocks.values_list("task_id", flat=True))
        due_tasks = (
            Task.objects.filter(user=user)
            .filter(Q(due_at__gte=start_at, due_at__lt=end_at) | Q(due_date__gte=start_date, due_date__lt=end_date))
            .exclude(status="dismissed")
            .exclude(id__in=block_task_ids)
            .prefetch_related("evidence__raw_item__connection")
            .order_by("due_at")
        )
        return Response(
            {
                "events": CalendarEventSerializer(events.order_by("starts_at"), many=True).data,
                "time_blocks": TimeBlockSerializer(blocks.order_by("starts_at"), many=True, context=context).data,
                "due_tasks": TaskSerializer(due_tasks, many=True, context=context).data,
            }
        )


class ProtectedTimeRuleListView(APIView):
    def get(self, request):
        # Reads never rewrite tasks; every rule or timezone change refreshes conflicts itself.
        rules = ProtectedTimeRule.objects.filter(user=request.user, archived_at__isnull=True)
        return Response(ProtectedTimeRuleSerializer(rules, many=True).data)

    @transaction.atomic
    def post(self, request):
        user = request.user
        lock_user_tasks(user.id)
        serializer = ProtectedTimeRuleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rule = serializer.save(user=user, timezone=get_planning_timezone(user))
        refresh_user_rest_conflicts(user)
        return Response(ProtectedTimeRuleSerializer(rule).data, status=status.HTTP_201_CREATED)


class ProtectedTimeRuleDetailView(APIView):
    def get_object(self, request, pk):
        return get_object_or_404(ProtectedTimeRule, pk=pk, user=request.user, archived_at__isnull=True)

    @transaction.atomic
    def patch(self, request, pk):
        lock_user_tasks(request.user.id)
        rule = self.get_object(request, pk)
        serializer = ProtectedTimeRuleSerializer(rule, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(timezone=get_planning_timezone(rule.user))
        refresh_user_rest_conflicts(rule.user)
        return Response(serializer.data)

    @transaction.atomic
    def delete(self, request, pk):
        lock_user_tasks(request.user.id)
        rule = self.get_object(request, pk)
        user = rule.user
        rule.delete()
        refresh_user_rest_conflicts(user)
        return Response(status=status.HTTP_204_NO_CONTENT)


IMPORTANT_SENDER_LIMIT = 50


class ImportantSenderListView(APIView):
    def get(self, request):
        senders = ImportantSender.objects.filter(user=request.user)
        return Response(ImportantSenderSerializer(senders, many=True).data)

    def post(self, request):
        user = request.user
        if ImportantSender.objects.filter(user=user).count() >= IMPORTANT_SENDER_LIMIT:
            raise ValidationError({"pattern": f"At most {IMPORTANT_SENDER_LIMIT} important senders are allowed."})
        serializer = ImportantSenderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        duplicate = {"pattern": "This pattern is already saved."}
        if ImportantSender.objects.filter(user=user, pattern__iexact=serializer.validated_data["pattern"]).exists():
            raise ValidationError(duplicate)
        try:
            with transaction.atomic():  # savepoint: a concurrent duplicate must not break the request
                sender = serializer.save(user=user)
        except IntegrityError:
            raise ValidationError(duplicate) from None
        return Response(ImportantSenderSerializer(sender).data, status=status.HTTP_201_CREATED)


class ImportantSenderDetailView(APIView):
    def delete(self, request, pk: int):
        sender = get_object_or_404(ImportantSender, pk=pk, user=request.user)
        sender.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ImportantReminderListView(APIView):
    """Open tasks from an important sender whose reminder has not been seen."""

    def get(self, request):
        user = request.user
        patterns = important_sender_patterns(user.id)
        if not patterns:
            return Response([])
        tasks = (
            Task.objects.filter(user=user, status__in=["todo", "needs_review"], important_reminder_seen_at__isnull=True)
            .prefetch_related("evidence__raw_item__connection", "time_blocks")
            .order_by("-created_at")
        )
        context = priority_context(user)
        context["important_sender_patterns"] = {user.id: patterns}
        matches = [task for task in tasks if match_important_sender(task_sender_values(task), patterns)]
        return Response(TaskSerializer(matches, many=True, context=context).data)


USAGE_RESET = "ai_usage_statistics_reset"


class AiStatusView(APIView):
    """The extraction engine in use plus this user's recent model usage."""

    def get(self, request):
        from apps.ai.engine import engine_for_user
        from apps.ai.models import AIRun
        from apps.ai.providers import engine_status, estimated_cost_usd
        from apps.ai.providers.llm_common import USAGE_KEYS

        since = timezone.now() - timedelta(days=30)
        # A reset only moves the start of the statistics window; no run is deleted.
        reset_at = AuditEvent.objects.filter(user=request.user, action=USAGE_RESET).order_by("-created_at").values_list("created_at", flat=True).first()
        if reset_at and reset_at > since:
            since = reset_at
        # Attempts that timed out before reaching any model (provider "pending") are not extractions.
        runs = AIRun.objects.filter(raw_item__connection__user=request.user, created_at__gte=since).exclude(provider="pending").order_by("-created_at")
        recent = list(runs.values("provider", "model", "status", "structured_output", "created_at", "error_message", "raw_item_id")[:500])
        # Failed attempts that a later retry recovered are not failures: count messages still failing now.
        still_failing = set(RawItem.objects.filter(
            connection__user=request.user, processing_status=ProcessingStatus.FAILED, ai_runs__created_at__gte=since,
        ).values_list("id", flat=True).distinct())
        latest_failure = next((run for run in recent if run["status"] == "failed" and run["raw_item_id"] in still_failing), None)
        # Text: each extraction call. Images: the separate image engine's calls; images the
        # text engine read in its own call are counted, but their tokens are part of that call.
        tally = {kind: {"tokens": {key: 0 for key in USAGE_KEYS}, "cost": 0.0} for kind in ("text", "images")}
        providers = {}
        images_read = images_with_text = 0
        for run in recent:
            providers[run["provider"]] = providers.get(run["provider"], 0) + 1
            output = run["structured_output"] if isinstance(run["structured_output"], dict) else {}
            calls = [("text", run["provider"], run["model"], output.get("usage"))]
            image_read = output.get("image_read")
            if isinstance(image_read, dict):
                calls.append(("images", image_read.get("provider"), image_read.get("model"), image_read.get("usage")))
            read = output.get("read_attachments") if isinstance(output.get("read_attachments"), dict) else {}
            count = read.get("images") if isinstance(read.get("images"), int) else 0
            images_read += count
            images_with_text += 0 if isinstance(image_read, dict) else count
            for kind, provider, model, reported in calls:
                if not isinstance(reported, dict):
                    continue
                counts = {key: reported[key] for key in USAGE_KEYS if isinstance(reported.get(key), int)}
                for key, value in counts.items():
                    tally[kind]["tokens"][key] += value
                # Each call is priced at its own provider's and model's list price.
                tally[kind]["cost"] += estimated_cost_usd(str(provider), str(model), counts) or 0.0
        usage = {key: tally["text"]["tokens"][key] + tally["images"]["tokens"][key] for key in USAGE_KEYS}
        cost = tally["text"]["cost"] + tally["images"]["cost"]
        prompt = usage["prompt_cache_hit_tokens"] + usage["prompt_cache_miss_tokens"]
        return Response({
            **engine_status(engine_for_user(request.user.id), check_availability=True),
            "usage": {
                "days": 30, "since": since, "reset_at": reset_at,
                "runs": sum(run["status"] == "succeeded" for run in recent), "failed": len(still_failing),
                "by_provider": providers, "last_run_at": recent[0]["created_at"] if recent else None,
                # While a message is still failing, show why (e.g. DeepSeek balance) on the engine panel.
                "last_failure": {"at": latest_failure["created_at"], "message": latest_failure["error_message"]} if latest_failure else None,
                "tokens": usage, "cache_hit_rate": round(usage["prompt_cache_hit_tokens"] / prompt, 3) if prompt else None,
                "estimated_cost_usd": round(cost, 4),
                "text": {"tokens": tally["text"]["tokens"], "estimated_cost_usd": round(tally["text"]["cost"], 4)},
                "images": {"read": images_read, "read_with_text": images_with_text, "tokens": tally["images"]["tokens"],
                           "estimated_cost_usd": round(tally["images"]["cost"], 4)},
            },
        })


class AiUsageResetView(APIView):
    def post(self, request):
        AuditEvent.objects.create(user=request.user, action=USAGE_RESET, entity_type="user", entity_id=str(request.user.id))
        return AiStatusView().get(request)


class ConnectionListView(APIView):
    def get(self, request):
        user = request.user
        connections = ensure_user_connections(user)
        return Response(SourceConnectionSerializer(connections, many=True).data)




class MockConnectView(APIView):
    def post(self, request, pk: int):
        user = request.user
        connection_obj = get_object_or_404(SourceConnection, pk=pk, user=user)
        if connection_obj.identity_kind == ConnectionIdentity.PROVIDER:
            raise ValidationError("Provider accounts cannot be changed by demo controls.")
        if connection_obj.provider == Provider.ZOOM:
            return Response(
                {"detail": "Zoom is a Phase 1 placeholder and cannot be mock-connected."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        requested = request.data.get("status")
        if requested in {ConnectionStatus.CONNECTED, ConnectionStatus.DISCONNECTED}:
            connection_obj.status = requested
        else:
            connection_obj.status = (
                ConnectionStatus.DISCONNECTED
                if connection_obj.status == ConnectionStatus.CONNECTED
                else ConnectionStatus.CONNECTED
            )
        connection_obj.mode = ConnectionMode.MOCK
        connection_obj.last_error = ""
        connection_obj.save(update_fields=["status", "mode", "last_error", "updated_at"])
        return Response(SourceConnectionSerializer(connection_obj).data)


class MockSyncView(APIView):
    def post(self, request, pk: int):
        user = request.user
        connection_obj = get_object_or_404(SourceConnection, pk=pk, user=user)
        if connection_obj.identity_kind == ConnectionIdentity.PROVIDER:
            raise ValidationError("Provider accounts cannot use demo sync.")
        if connection_obj.provider == Provider.ZOOM:
            return Response(
                {"detail": "Zoom is a Phase 1 placeholder and cannot run mock sync."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        connection_obj.status = ConnectionStatus.SYNCING
        connection_obj.save(update_fields=["status", "updated_at"])
        run = SyncRun.objects.create(connection=connection_obj, status=SyncRunStatus.STARTED, received_count=1)
        try:
            envelope = build_mock_event(connection_obj.provider, connection_obj.id)
            raw_item, created = ingest_event(envelope, user_id=user.id)
            connection_obj.status = ConnectionStatus.CONNECTED
            connection_obj.last_sync_at = timezone.now()
            connection_obj.last_error = ""
            connection_obj.save(update_fields=["status", "last_sync_at", "last_error", "updated_at"])
            run.status = SyncRunStatus.FINISHED
            run.finished_at = timezone.now()
            run.created_count = 1 if created else 0
            run.skipped_count = 0 if created else 1
            run.save()
            return Response({"raw_item_id": raw_item.id, "created": created, "connection": SourceConnectionSerializer(connection_obj).data})
        except Exception as exc:
            connection_obj.status = ConnectionStatus.ERROR
            connection_obj.last_error = str(exc)
            connection_obj.save(update_fields=["status", "last_error", "updated_at"])
            run.status = SyncRunStatus.FAILED
            run.finished_at = timezone.now()
            run.failed_count = 1
            run.error_message = str(exc)
            run.save()
            raise


class MockEventView(APIView):
    def post(self, request):
        serializer = MockEventEnvelopeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        envelope = EventEnvelope.from_dict(serializer.validated_data)
        raw_item, created = ingest_event(envelope, user_id=request.user.id)
        return Response({"raw_item_id": raw_item.id, "created": created, "processing_status": raw_item.processing_status}, status=status.HTTP_201_CREATED)
