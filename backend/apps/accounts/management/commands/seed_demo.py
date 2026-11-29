from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.services import get_demo_user
from apps.inbox.services.ingest import ingest_event
from apps.integrations.models import ConnectionStatus, Provider
from apps.integrations.providers.mock import COMPLETED_DEMO_TASK_TITLES, build_mock_events
from apps.integrations.services import ensure_demo_connections
from apps.work.models import CalendarEvent, Task, TaskStatus
from apps.work.services.processing import process_raw_item


class Command(BaseCommand):
    help = "Create idempotent local demo user, connections, calendar event, and mock tasks."

    def handle(self, *args, **options):
        user = get_demo_user()
        connections = ensure_demo_connections(user)
        for connection in connections:
            if connection.provider != Provider.ZOOM:
                connection.status = ConnectionStatus.CONNECTED
                connection.save(update_fields=["status", "updated_at"])
                for envelope in build_mock_events(connection.provider, connection.id):
                    raw_item, _ = ingest_event(envelope, user_id=user.id, enqueue=False)
                    process_raw_item(raw_item.id, user_id=user.id)

        Task.objects.filter(user=user, title__in=COMPLETED_DEMO_TASK_TITLES).update(status=TaskStatus.COMPLETED, completed_at=timezone.now())

        demo_zone = ZoneInfo("Australia/Sydney")
        starts_at = (timezone.localtime(timezone.now(), demo_zone) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        CalendarEvent.objects.get_or_create(
            user=user,
            source_connection=next(item for item in connections if item.provider == Provider.GMAIL),
            external_id="demo-calendar-phase1-review",
            defaults={
                "title": "Phase 1 review window",
                "starts_at": starts_at,
                "ends_at": starts_at + timedelta(hours=1),
                "metadata": {"demo": True},
            },
        )
        self.stdout.write(self.style.SUCCESS("Demo data is ready."))
