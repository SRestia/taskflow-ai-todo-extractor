from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.integrations.models import OAuthAttempt, OAuthCredential, SourceConnection
from apps.integrations.security import CredentialError, cipher, unseal


class Command(BaseCommand):
    help = "Re-encrypt source credentials and active OAuth attempts with the first configured key."

    def handle(self, *args, **options):
        changed = 0
        try:
            engine = cipher()
            ids = set(OAuthCredential.objects.values_list("connection_id", flat=True)) | set(OAuthAttempt.objects.filter(consumed_at__isnull=True).values_list("connection_id", flat=True))
            for connection_id in sorted(ids):
                with transaction.atomic():
                    connection = SourceConnection.objects.select_for_update().get(pk=connection_id)
                    credential = OAuthCredential.objects.filter(connection=connection).first()
                    if credential:
                        unseal(credential.encrypted_tokens, connection=connection)
                        credential.encrypted_tokens = engine.rotate(credential.encrypted_tokens.encode()).decode()
                        credential.save(update_fields=["encrypted_tokens", "updated_at"])
                        changed += 1
                    for attempt in OAuthAttempt.objects.filter(connection=connection, consumed_at__isnull=True):
                        unseal(attempt.encrypted_verifier, connection=connection)
                        attempt.encrypted_verifier = engine.rotate(attempt.encrypted_verifier.encode()).decode()
                        attempt.save(update_fields=["encrypted_verifier"])
            self.stdout.write(f"Rotated {changed} credentials. No token values were printed.")
        except CredentialError:
            raise CommandError("Rotation failed: check key configuration and ownership binding. Keep the old keys available.") from None
