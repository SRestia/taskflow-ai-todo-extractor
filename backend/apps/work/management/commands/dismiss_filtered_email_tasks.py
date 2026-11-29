"""Review or reversibly dismiss untouched AI tasks sourced from clear bulk email."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.ai.email_filter import classify_email, FILTER_MODEL
from apps.ai.schemas import ContentBundle
from apps.audit.models import AuditEvent
from apps.work.models import Task
from apps.work.services.ownership import lock_user_tasks
from apps.work.services.duplicates import retire_matches, refresh_review


class Command(BaseCommand):
    help = "Dry-run by default. Dismiss only untouched, unfinished, single-source AI marketing-email tasks. Never deletes data."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        user_id = options["user_id"]
        if user_id <= 0:
            raise CommandError("--user-id must be positive")
        counts = {"eligible": 0, "dismissed": 0, "protected_or_unclassified": 0}
        ids = Task.objects.filter(user_id=user_id, created_by_ai=True, user_modified=False,
                                  status__in=["todo", "needs_review"], merged_into__isnull=True).values_list("id", flat=True)
        for task_id in ids.iterator():
            with transaction.atomic():
                lock_user_tasks(user_id)
                task = Task.objects.select_for_update().get(pk=task_id, user_id=user_id)
                if (not task.created_by_ai or task.user_modified or task.status not in {"todo", "needs_review"}
                        or task.completed_at is not None or task.merged_into_id or task.time_blocks.exists()
                        or task.merged_tasks.exists()):
                    counts["protected_or_unclassified"] += 1
                    continue
                evidence = list(task.evidence.select_related("raw_item__connection"))
                if len(evidence) != 1 or evidence[0].raw_item.connection.user_id != user_id:
                    counts["protected_or_unclassified"] += 1
                    continue
                raw = evidence[0].raw_item
                decision = classify_email(ContentBundle(
                    subject=raw.subject, text=raw.text, attachments=list(raw.attachments.values("filename")),
                    source_label=raw.connection.get_provider_display(), event_type=raw.event_type,
                    structured_payload=raw.raw_payload, reference_at=raw.occurred_at,
                ))
                if not decision:
                    counts["protected_or_unclassified"] += 1
                    continue
                counts["eligible"] += 1
                # IDs and fixed categories only: never print email subjects/bodies or addresses.
                self.stdout.write(f"task_id={task.id} raw_item_id={raw.id} reason={decision.reason}")
                if options["apply"]:
                    prior = task.status
                    task.status = "dismissed"
                    task.save(update_fields=["status", "updated_at"])
                    affected = retire_matches(task)
                    for related in Task.objects.filter(user_id=user_id, id__in=affected).exclude(pk=task.id):
                        refresh_review(related)
                    AuditEvent.objects.create(user_id=user_id, action="email_filter_task_dismissed",
                        entity_type="Task", entity_id=str(task.id), metadata={"before_status": prior,
                            "after_status": "dismissed", "raw_item_id": raw.id, "filter_version": FILTER_MODEL,
                            "category": decision.category, "signals": list(decision.signals)})
                    counts["dismissed"] += 1
        self.stdout.write(f"mode={'apply' if options['apply'] else 'dry-run'} " + " ".join(f"{key}={value}" for key, value in counts.items()))
