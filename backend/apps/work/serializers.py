from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from rest_framework import serializers
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from zoneinfo import ZoneInfo
from apps.accounts.services import get_planning_timezone
from apps.timezones import possible_instants

from apps.work.models import CalendarEvent, DuplicateCandidate, DuplicateCandidateStatus, ProtectedTimeRule, Task, TaskEvidence, TimeBlock
from apps.work.services.protected_time import active_rules, protected_time_conflicts, sync_task_rest_conflict
from apps.work.services.ownership import lock_user_tasks, validate_task_ownership
from apps.work.services.review import TEMPORAL_REASONS
from apps.work.services.priority import serialized_priority
from apps.work.services.duplicates import owned_evidence, task_meeting_url
from apps.work.services.important import important_sender_patterns, match_important_sender, task_sender_values


def connection_email(connection):
    if connection.identity_kind != "provider":
        return ""
    value = connection.display_name.strip()
    try:
        validate_email(value)
    except ValidationError:
        return ""
    return value


class TaskEvidenceSerializer(serializers.ModelSerializer):
    provider = serializers.CharField(source="raw_item.connection.provider", read_only=True)
    raw_item_subject = serializers.CharField(source="raw_item.subject", read_only=True)
    permalink = serializers.SerializerMethodField()
    sender = serializers.SerializerMethodField()
    account = serializers.SerializerMethodField()

    class Meta:
        model = TaskEvidence
        fields = ["id", "raw_item", "provider", "source_label", "raw_item_subject", "excerpt", "permalink", "sender", "account", "created_at"]
        read_only_fields = fields

    def get_account(self, obj):
        connection = obj.raw_item.connection
        return {"id": connection.id, "label": connection.display_name, "email": connection_email(connection)}

    def get_sender(self, obj):
        from apps.integrations.models import SourceConnection

        connection = obj.raw_item.connection
        author = obj.raw_item.author if isinstance(obj.raw_item.author, dict) else {}
        email = str(author.get("email") or "").strip()
        name = str(author.get("name") or author.get("display_name") or "").strip()
        cache = self.context.setdefault("sender_account_emails", {})
        if connection.user_id not in cache:
            cache[connection.user_id] = {
                connection_email(item).casefold()
                for item in SourceConnection.objects.filter(user_id=connection.user_id, identity_kind="provider")
                if connection_email(item)
            }
        # Slack identifies people by user ID, not email; the connection's account ID is the user's own.
        own_slack = (connection.provider == "slack" and connection.identity_kind == "provider"
                     and bool(author.get("id")) and author.get("id") == connection.provider_account_id)
        return {"name": name, "email": email, "is_self": own_slack or bool(email and email.casefold() in cache[connection.user_id])}

    def get_permalink(self, obj):
        raw = obj.raw_item
        if raw.connection.provider == "slack" and not raw.permalink and isinstance(raw.raw_payload, dict):
            # Messages synced before Slack links were stored still carry their channel and timestamp.
            from apps.integrations.providers.slack.slack import slack_permalink
            return slack_permalink(raw.raw_payload.get("slack_channel_id"), raw.raw_payload.get("slack_message_ts"))
        try:
            url = urlsplit(obj.raw_item.permalink)
        except ValueError:
            return ""
        if url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password:
            return ""
        email = connection_email(obj.raw_item.connection)
        if obj.raw_item.connection.provider == "gmail" and url.hostname == "mail.google.com":
            # A numeric /u/ path can select the wrong signed-in Google account.
            if not email:
                return ""
            query = [(key, value) for key, value in parse_qsl(url.query) if key != "authuser"]
            query.append(("authuser", email))
            return urlunsplit(("https", "mail.google.com", "/mail/", urlencode(query), url.fragment))
        return obj.raw_item.permalink


def task_source(task):
    evidence = next(iter(owned_evidence(task)), None)
    if not evidence:
        return None
    return {"provider": evidence.raw_item.connection.provider, "label": evidence.source_label}


class DuplicateTaskSummarySerializer(serializers.ModelSerializer):
    priority = serializers.SerializerMethodField()
    starts_at = serializers.SerializerMethodField()
    ends_at = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = ["id", "title", "status", "priority", "due_at", "due_date", "starts_at", "ends_at"]

    def get_starts_at(self, obj):
        block = obj.first_time_block()
        return block.starts_at if block else None

    def get_priority(self, obj):
        return serialized_priority(obj, self.context)

    def get_ends_at(self, obj):
        block = obj.first_time_block()
        return block.ends_at if block else None


class DuplicateCandidateSerializer(serializers.ModelSerializer):
    other_task = serializers.SerializerMethodField()

    class Meta:
        model = DuplicateCandidate
        fields = ["id", "score", "reasons", "status", "other_task", "created_at"]

    def get_other_task(self, obj):
        owner = self.context.get("owner")
        other = obj.candidate_task if owner and obj.task_id == owner.id else obj.task
        return DuplicateTaskSummarySerializer(other, context=self.context).data


class TaskSerializer(serializers.ModelSerializer):
    priority = serializers.SerializerMethodField()
    evidence = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()
    meeting_url = serializers.SerializerMethodField()
    starts_at = serializers.SerializerMethodField()
    ends_at = serializers.SerializerMethodField()
    duplicate_candidates = serializers.SerializerMethodField()
    important_sender = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = [
            "id",
            "title",
            "description",
            "status",
            "is_starred",
            "priority",
            "ai_importance",
            "due_at",
            "due_date",
            "starts_at",
            "ends_at",
            "assignee",
            "confidence",
            "created_by_ai",
            "user_modified",
            "merged_into",
            "review_reasons",
            "important_sender",
            "important_reminder_seen_at",
            "time_interpretation",
            "completed_at",
            "created_at",
            "updated_at",
            "evidence",
            "source",
            "meeting_url",
            "duplicate_candidates",
        ]
        read_only_fields = ["ai_importance", "created_by_ai", "review_reasons", "important_sender", "important_reminder_seen_at", "time_interpretation", "starts_at", "ends_at", "created_at", "updated_at", "completed_at", "evidence", "source", "meeting_url", "duplicate_candidates"]

    def get_source(self, obj: Task) -> dict | None:
        return task_source(obj)

    def get_priority(self, obj):
        return serialized_priority(obj, self.context)

    def get_meeting_url(self, obj: Task) -> str:
        return task_meeting_url(obj)

    def get_important_sender(self, obj: Task) -> dict | None:
        # One pattern query per user per request; senders come from prefetched evidence.
        cache = self.context.setdefault("important_sender_patterns", {})
        user_id = obj.user_id
        if user_id not in cache:
            cache[user_id] = important_sender_patterns(user_id)
        patterns = cache[user_id]
        if not patterns:
            return None
        return match_important_sender(task_sender_values(obj), patterns)

    def get_starts_at(self, obj: Task):
        block = obj.first_time_block()
        return block.starts_at if block else None

    def get_evidence(self, obj: Task):
        return TaskEvidenceSerializer(owned_evidence(obj), many=True, context=self.context).data

    def get_ends_at(self, obj: Task):
        block = obj.first_time_block()
        return block.ends_at if block else None

    def get_duplicate_candidates(self, obj: Task):
        from django.db.models import Q

        matches = DuplicateCandidate.objects.filter(
            Q(task=obj) | Q(candidate_task=obj), status=DuplicateCandidateStatus.PENDING,
            user_id=obj.user_id, task__user_id=obj.user_id, candidate_task__user_id=obj.user_id,
        ).exclude(task__status="dismissed").exclude(candidate_task__status="dismissed").select_related("task", "candidate_task").prefetch_related("task__time_blocks", "candidate_task__time_blocks")
        return DuplicateCandidateSerializer(matches, many=True, context={**self.context, "owner": obj}).data


class TaskInputSerializer(serializers.ModelSerializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            return super().to_internal_value(data)
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({field: "This field cannot be written." for field in sorted(unknown)})
        return super().to_internal_value(data)


class UserTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        try:
            parsed = parse_datetime(value) if isinstance(value, str) else value
        except ValueError:
            parsed = None
        if parsed is not None and getattr(parsed, "tzinfo", None) is None:
            request = self.context.get("request")
            user = request.user if request else getattr(self.parent.instance, "user", None)
            zone = ZoneInfo(get_planning_timezone(user)) if user else ZoneInfo("Australia/Sydney")
            options = possible_instants(parsed, zone)
            if len(options) != 1:
                raise serializers.ValidationError("This local time is missing or repeated during daylight saving. Provide an explicit UTC offset.")
            return options[0]
        return super().to_internal_value(value)


def confirm_task_time(task, data):
    if not (data.get("starts_at") is not None or data.get("due_at") is not None or data.get("due_date") is not None):
        return
    task.review_reasons = [reason for reason in task.review_reasons if reason not in TEMPORAL_REASONS]
    task.time_interpretation = {**task.time_interpretation, "previous_interpretation": {key: value for key, value in task.time_interpretation.items() if key != "previous_interpretation"}, "timezone_basis": "user_confirmed", "planning_timezone": get_planning_timezone(task.user)}
    if not task.review_reasons and task.status == "needs_review":
        task.status = "todo"


class TaskPatchSerializer(TaskInputSerializer):
    due_at = UserTimeField(required=False, allow_null=True)
    starts_at = UserTimeField(write_only=True, required=False, allow_null=True)
    ends_at = UserTimeField(write_only=True, required=False, allow_null=True)
    important_reminder_seen = serializers.BooleanField(write_only=True, required=False)

    class Meta:
        model = Task
        fields = ["title", "status", "is_starred", "priority", "due_at", "due_date", "assignee", "description", "starts_at", "ends_at", "important_reminder_seen"]

    def validate(self, attrs):
        if attrs.get("due_at") is not None and attrs.get("due_date") is not None:
            raise serializers.ValidationError("Use a due date or an exact due time, not both.")
        return validate_schedule_fields(self, attrs)

    @transaction.atomic
    def update(self, instance, validated_data):
        from apps.work.services.duplicates import DuplicateConflict, detect_duplicate_candidates, refresh_review, retire_matches

        lock_user_tasks(instance.user_id)
        instance = Task.objects.select_for_update().get(pk=instance.pk, user_id=instance.user_id)
        validate_task_ownership(instance, instance.user_id)
        if instance.merged_into_id:
            raise DuplicateConflict("This task has been merged. Edit the retained task instead.")
        if set(validated_data) == {"is_starred"}:
            # A personal star must not confirm uncertain times or alter review/status fields.
            instance.is_starred = validated_data["is_starred"]
            instance.save(update_fields=["is_starred", "updated_at"])
            return instance
        if set(validated_data) == {"important_reminder_seen"}:
            # "Seen" only hides this task's reminder; it never changes times or status.
            if validated_data["important_reminder_seen"]:
                instance.important_reminder_seen_at = timezone.now()
                instance.save(update_fields=["important_reminder_seen_at", "updated_at"])
            return instance
        validated_data.pop("important_reminder_seen", None)  # only honoured on its own, as above
        confirm_task_time(instance, validated_data)
        schedule_supplied = "starts_at" in validated_data
        starts_at = validated_data.pop("starts_at", None)
        ends_at = validated_data.pop("ends_at", None)
        if validated_data.get("due_at") is not None:
            instance.due_date = None
        if validated_data.get("due_date") is not None:
            instance.due_at = None
        was_completed = instance.status == "completed"
        for key, value in validated_data.items():
            setattr(instance, key, value)
        # Re-sending "completed" must not move the frozen priority reference.
        if instance.status != "completed":
            instance.completed_at = None
        elif not was_completed:
            instance.completed_at = timezone.now()
        instance.user_modified = True
        instance.save()
        if schedule_supplied:
            self.sync_time_block(instance, starts_at, ends_at)
        if instance.status == "dismissed":
            affected = retire_matches(instance)
            for other in Task.objects.filter(pk__in=affected, user_id=instance.user_id):
                refresh_review(other)
        elif schedule_supplied or any(field in validated_data for field in {"title", "description", "due_at", "due_date"}):
            detect_duplicate_candidates(instance)
        elif instance.review_reasons:
            refresh_review(instance)
        instance.refresh_from_db()
        return instance

    def sync_time_block(self, task, starts_at, ends_at):
        if starts_at is None and ends_at is None:
            task.time_blocks.all().delete()
            sync_task_rest_conflict(task, None, None)
            return

        block = task.time_blocks.order_by("id").first()
        if block is None:
            block = TimeBlock.objects.create(user=task.user, task=task, starts_at=starts_at, ends_at=ends_at)
        else:
            block.starts_at = starts_at
            block.ends_at = ends_at
            block.save(update_fields=["starts_at", "ends_at", "updated_at"])
            task.time_blocks.exclude(pk=block.pk).delete()
        sync_task_rest_conflict(task, block.starts_at, block.ends_at)


class TaskCreateSerializer(TaskInputSerializer):
    due_at = UserTimeField(required=False, allow_null=True)
    starts_at = UserTimeField(write_only=True, required=False, allow_null=True)
    ends_at = UserTimeField(write_only=True, required=False, allow_null=True)

    class Meta:
        model = Task
        fields = ["title", "description", "is_starred", "priority", "due_at", "due_date", "assignee", "starts_at", "ends_at"]

    def validate(self, attrs):
        if attrs.get("due_at") is not None and attrs.get("due_date") is not None:
            raise serializers.ValidationError("Use a due date or an exact due time, not both.")
        return validate_schedule_fields(self, attrs)

    @transaction.atomic
    def create(self, validated_data):
        lock_user_tasks(validated_data["user"].id)
        starts_at = validated_data.pop("starts_at", None)
        ends_at = validated_data.pop("ends_at", None)
        task = Task.objects.create(created_by_ai=False, user_modified=True, **validated_data)
        if starts_at is not None and ends_at is not None:
            block = TimeBlock.objects.create(user=task.user, task=task, starts_at=starts_at, ends_at=ends_at)
            sync_task_rest_conflict(task, block.starts_at, block.ends_at)
        from apps.work.services.duplicates import detect_duplicate_candidates

        detect_duplicate_candidates(task)
        return task


def validate_schedule_fields(serializer, attrs):
    starts_supplied = "starts_at" in serializer.initial_data
    ends_supplied = "ends_at" in serializer.initial_data
    if starts_supplied != ends_supplied:
        raise serializers.ValidationError("Start and end times must be provided together.")
    if not starts_supplied:
        return attrs

    starts_at = attrs.get("starts_at")
    ends_at = attrs.get("ends_at")
    if (starts_at is None) != (ends_at is None):
        raise serializers.ValidationError("Start and end times must both be set or both be empty.")
    if starts_at is not None and ends_at <= starts_at:
        raise serializers.ValidationError({"ends_at": "End time must be after start time."})
    return attrs


class CalendarEventSerializer(serializers.ModelSerializer):
    provider = serializers.CharField(source="source_connection.provider", read_only=True)
    kind = serializers.SerializerMethodField()

    class Meta:
        model = CalendarEvent
        fields = ["id", "kind", "provider", "title", "starts_at", "ends_at", "all_day", "metadata"]

    def get_kind(self, obj):
        return "event"


class TimeBlockSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source="task.title", read_only=True)
    priority = serializers.SerializerMethodField()
    task_status = serializers.CharField(source="task.status", read_only=True)
    task_description = serializers.CharField(source="task.description", read_only=True)
    task_confidence = serializers.DecimalField(source="task.confidence", max_digits=3, decimal_places=2, read_only=True)
    task_source = serializers.SerializerMethodField()
    evidence_excerpt = serializers.SerializerMethodField()
    meeting_url = serializers.SerializerMethodField()
    kind = serializers.SerializerMethodField()
    rest_conflict = serializers.SerializerMethodField()
    rest_conflict_labels = serializers.SerializerMethodField()
    task_evidence = serializers.SerializerMethodField()
    task_review_reasons = serializers.JSONField(source="task.review_reasons", read_only=True)
    task_time_interpretation = serializers.JSONField(source="task.time_interpretation", read_only=True)
    task_created_by_ai = serializers.BooleanField(source="task.created_by_ai", read_only=True)
    task_is_starred = serializers.BooleanField(source="task.is_starred", read_only=True)

    class Meta:
        model = TimeBlock
        fields = [
            "id",
            "kind",
            "task",
            "title",
            "priority",
            "starts_at",
            "ends_at",
            "status",
            "task_status",
            "task_description",
            "task_confidence",
            "task_source",
            "evidence_excerpt",
            "meeting_url",
            "rest_conflict",
            "rest_conflict_labels",
            "task_evidence",
            "task_review_reasons",
            "task_time_interpretation",
            "task_created_by_ai",
            "task_is_starred",
        ]

    def get_kind(self, obj):
        return "time_block"

    def get_priority(self, obj):
        return serialized_priority(obj.task, self.context)

    def get_task_evidence(self, obj):
        return TaskEvidenceSerializer(owned_evidence(obj.task), many=True, context=self.context).data

    def get_task_source(self, obj):
        return task_source(obj.task)

    def get_evidence_excerpt(self, obj):
        evidence = next(iter(owned_evidence(obj.task)), None)
        return evidence.excerpt if evidence else ""

    def get_meeting_url(self, obj):
        return task_meeting_url(obj.task)

    def get_rest_conflict(self, obj):
        return obj.task.status not in {"completed", "dismissed"} and bool(self._rest_conflicts(obj))

    def get_rest_conflict_labels(self, obj):
        return [rule.label for rule in self._rest_conflicts(obj)] if self.get_rest_conflict(obj) else []

    def _rest_conflicts(self, obj):
        if not hasattr(obj, "_protected_time_conflicts"):
            # Load each owner's rules once per response, not once per block.
            rules = self.context.setdefault("protected_rules", {})
            if obj.user_id not in rules:
                rules[obj.user_id] = active_rules(obj.user_id)
            obj._protected_time_conflicts = protected_time_conflicts(obj.user, obj.starts_at, obj.ends_at, rules[obj.user_id])
        return obj._protected_time_conflicts


class ProtectedTimeRuleSerializer(serializers.ModelSerializer):
    weekday_label = serializers.SerializerMethodField()

    class Meta:
        model = ProtectedTimeRule
        fields = ["id", "weekday", "weekday_label", "start_time", "end_time", "all_day", "label", "timezone", "enabled"]
        read_only_fields = ["weekday_label", "timezone"]

    def validate_weekday(self, value):
        if value < 0 or value > 6:
            raise serializers.ValidationError("Weekday must be between 0 (Monday) and 6 (Sunday).")
        return value

    def validate(self, attrs):
        all_day = attrs.get("all_day", getattr(self.instance, "all_day", False))
        start_time = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end_time = attrs.get("end_time", getattr(self.instance, "end_time", None))
        if not all_day and (start_time is None or end_time is None):
            raise serializers.ValidationError("Start and end times are required unless all day is selected.")
        return attrs

    def get_weekday_label(self, obj):
        return obj.get_weekday_display()
