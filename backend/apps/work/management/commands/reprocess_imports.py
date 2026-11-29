"""Re-run extraction on a user's saved imports with the configured text model.

Dry-run by default: the model is called but nothing is written. With --apply,
only imports that never produced a task (ignored or failed) are processed again;
imports whose tasks were reviewed or dismissed are left alone so dismissed
noise never comes back. Output is IDs, decisions and task titles only.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.ai.router import ModelRouter
from apps.audit.models import AuditEvent
from apps.inbox.models import ProcessingStatus, RawItem
from apps.work.services.processing import bundle_for, process_raw_item


class Command(BaseCommand):
    help = "Dry-run by default. Re-extract a user's imports that produced no task; never touches existing tasks."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int, required=True)
        parser.add_argument("--provider", help="Only imports from this source, e.g. gmail.")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        user_id = options["user_id"]
        if user_id <= 0:
            raise CommandError("--user-id must be positive")
        items = RawItem.objects.filter(connection__user_id=user_id).select_related("connection", "connection__user").order_by("id")
        if options["provider"]:
            items = items.filter(connection__provider=options["provider"])
        router = ModelRouter()
        counts = {"seen": 0, "eligible": 0, "kept_existing_tasks": 0, "would_create": 0, "reprocessed": 0, "created": 0}
        for item in items:
            counts["seen"] += 1
            has_tasks = item.task_evidence.exists()
            result, _, provider, model = router.extract(bundle_for(item))
            label = "has-tasks" if has_tasks else item.processing_status
            decision = f"{len(result.tasks)} task(s)" if result.tasks else result.reasoning_summary.split(".")[0]
            self.stdout.write(f"raw_item_id={item.id} [{label}] {provider}/{model}: {decision}")
            for task in result.tasks:
                when = task.starts_at or task.due_at or task.due_date or "no time"
                review = f" review={','.join(task.review_reasons)}" if task.review_reasons else ""
                self.stdout.write(f"    - {task.title} | {when}{review}")
            if has_tasks or item.processing_status not in {ProcessingStatus.IGNORED, ProcessingStatus.FAILED}:
                counts["kept_existing_tasks"] += int(has_tasks)
                continue
            counts["eligible"] += 1
            counts["would_create"] += len(result.tasks)
            if not options["apply"]:
                continue
            before = item.processing_status
            # RETRYING is the state process_raw_item accepts for a new attempt.
            RawItem.objects.filter(pk=item.pk, processing_status=before).update(processing_status=ProcessingStatus.RETRYING)
            tasks = process_raw_item(item.pk, user_id=user_id)
            counts["reprocessed"] += 1
            counts["created"] += len(tasks)
            AuditEvent.objects.create(user_id=user_id, action="raw_item_reprocessed", entity_type="raw_item", entity_id=str(item.id),
                                      metadata={"before_status": before, "provider": provider, "model": model, "tasks_created": len(tasks)})
        self.stdout.write(f"mode={'apply' if options['apply'] else 'dry-run'} " + " ".join(f"{key}={value}" for key, value in counts.items()))
