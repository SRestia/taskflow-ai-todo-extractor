from django.core.management.base import BaseCommand
from apps.inbox.services.recovery import recover_pending_imports


class Command(BaseCommand):
    help = "Retry persisted queue delivery intents and recover stale import jobs."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        limit = max(1, min(options["limit"], 500))
        self.stdout.write(f"Imports delivered: {recover_pending_imports(limit)}")
