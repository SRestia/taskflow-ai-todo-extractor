import uuid
from dataclasses import replace
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.inbox.services.attachments import store_attachment
from apps.inbox.services.ingest import ingest_event
from apps.integrations.authorization import access_token, retry_revocation
from apps.integrations.models import AuthorizationStatus, ConnectionIdentity, ConnectionStatus, OAuthCredential, SourceConnection, SyncCursor, SyncRun
from apps.integrations.providers.errors import ProviderError, normalized_or_none
from apps.integrations.providers.registry import REAL_PROVIDERS, client_for
from apps.integrations.providers.google.gmail import GmailClient, INBOX_SCOPE_VERSION
from apps.integrations.security import CredentialError


def queue_sync(connection_id, *, user_id):
    with transaction.atomic():
        connection = SourceConnection.objects.select_for_update().get(pk=connection_id, user_id=user_id, user__is_active=True)
        if connection.provider not in REAL_PROVIDERS or connection.identity_kind != ConnectionIdentity.PROVIDER:
            raise ProviderError("invalid")
        if connection.authorization_status != AuthorizationStatus.AUTHORIZED:
            raise ProviderError("reauth")
        current = SyncRun.objects.filter(connection=connection, status__in=["queued", "started"]).first()
        if current:
            return current
        if connection.next_sync_at and connection.next_sync_at > timezone.now() and (connection.status == ConnectionStatus.ERROR or connection.provider == "slack"):
            raise ProviderError("rate_limit", (connection.next_sync_at - timezone.now()).total_seconds())
        credential = OAuthCredential.objects.filter(connection=connection).first()
        if credential is None:
            raise ProviderError("reauth")
        run = SyncRun.objects.create(connection=connection, status="queued", grant_revision=credential.revision)
        connection.status = ConnectionStatus.SYNCING
        connection.save(update_fields=["status", "updated_at"])
    dispatch_sync(run.id, user_id=user_id)
    run.refresh_from_db()
    return run


def dispatch_sync(run_id, *, user_id):
    from apps.integrations.tasks import sync_connection_task
    try:
        sync_connection_task.delay(run_id, user_id)
    except Exception:
        # The committed queued row is the durable intent; beat retries publication.
        SyncRun.objects.filter(pk=run_id, connection__user_id=user_id, status="queued").update(
            next_retry_at=timezone.now() + timedelta(seconds=30), error_message="Sync queue unavailable. Retry scheduled.",
        )


def assert_grant(connection_id, user_id, run_id, lease, revision):
    connection = SourceConnection.objects.select_for_update().get(pk=connection_id, user_id=user_id, user__is_active=True)
    if connection.authorization_status != AuthorizationStatus.AUTHORIZED or not OAuthCredential.objects.filter(connection=connection, revision=revision).exists():
        raise ProviderError("reauth")
    if not SyncRun.objects.filter(pk=run_id, connection=connection, status="started", lease=lease).exists():
        raise ProviderError("reauth")
    return connection


def run_sync(run_id, *, user_id):
    with transaction.atomic():
        owned = SyncRun.objects.select_related("connection").get(pk=run_id, connection__user_id=user_id, connection__user__is_active=True)
        connection = SourceConnection.objects.select_for_update().get(pk=owned.connection_id, user_id=user_id)
        run = SyncRun.objects.select_for_update().get(pk=run_id)
        if run.status != "queued" or (run.next_retry_at and run.next_retry_at > timezone.now()):
            return
        lease = uuid.uuid4()
        run.status, run.lease, run.lease_started_at = "started", lease, timezone.now()
        run.attempt_count += 1
        run.error_message = ""
        run.save()
        revision = run.grant_revision
        cursor, _ = SyncCursor.objects.get_or_create(connection=connection, resource_type="gmail_messages" if connection.provider == "gmail" else connection.provider + "_items")
        state = dict(cursor.cursor_data)

    if connection.provider != "gmail":
        return run_provider_pages(connection, run, cursor, state, lease, revision, user_id)

    client = GmailClient()
    token = None

    def fetch(path, **params):
        nonlocal token
        if token is None:
            token = access_token(connection.id, user_id=user_id, revision=revision)
        try:
            return client.get(path, token, **params)
        except ProviderError as exc:
            if exc.kind != "reauth":
                raise
            token = access_token(connection.id, user_id=user_id, revision=revision, force_refresh=True)
            return client.get(path, token, **params)

    try:
        if state.get("mailbox_scope") != INBOX_SCOPE_VERSION:
            # Old all-mail history/page cursors cannot be reused for Inbox.
            # The bounded resync keeps prior RawItems/tasks and dedupes by event ID.
            state = start_full(fetch)
        for _ in range(settings.SOURCE_SYNC_PAGES_PER_RUN):
            if state["phase"] == "full":
                page = fetch("messages", q=f"after:{state['after']}", labelIds=["INBOX"], maxResults=50, **({"pageToken": state["page"]} if state.get("page") else {}))
                ids = [item["id"] for item in page.get("messages", [])]
            else:
                try:
                    page = fetch("history", startHistoryId=state["history_id"], labelId="INBOX", historyTypes=["messageAdded", "labelAdded"], maxResults=100,
                                 **({"pageToken": state["page"]} if state.get("page") else {}))
                except ProviderError as exc:
                    if exc.kind != "cursor_expired":
                        raise
                    state = {**start_full(fetch), "history_gap_at": timezone.now().isoformat()}
                    continue
                ids = client.inbox_history_ids(page)
            for message_id in ids:
                try:
                    data = fetch("messages/" + message_id, format="full")
                except ProviderError as exc:
                    if exc.kind == "missing":
                        continue
                    raise
                if not client.is_inbox_message(data):
                    continue
                envelope = normalized_or_none(client.normalize, data, connection.id, account_email=connection.display_name)
                if envelope is not None:
                    envelope = load_gmail_attachments(client, fetch, envelope, user_id=user_id)
                with transaction.atomic():
                    assert_grant(connection.id, user_id, run_id, lease, revision)
                    current = SyncRun.objects.get(pk=run_id)
                    if envelope is None:
                        current.failed_count += 1
                    else:
                        _, created = ingest_event(envelope, user_id=user_id)
                        current.received_count += 1
                        current.created_count += int(created)
                        current.skipped_count += int(not created)
                    current.save(update_fields=["received_count", "created_count", "skipped_count", "failed_count"])
            more = page.get("nextPageToken")
            state["page"] = more or ""
            if not more:
                history_id = state["base_history"] if state["phase"] == "full" else page.get("historyId", state["history_id"])
                state = {"mailbox_scope": INBOX_SCOPE_VERSION, "phase": "history", "history_id": str(history_id), "page": "",
                         **({"history_gap_at": state["history_gap_at"]} if state.get("history_gap_at") else {})}
            with transaction.atomic():
                assert_grant(connection.id, user_id, run_id, lease, revision)
                SyncCursor.objects.filter(pk=cursor.id).update(cursor_data=state)
                SyncRun.objects.filter(pk=run_id, lease=lease).update(lease_started_at=timezone.now())
            if not more:
                break
        with transaction.atomic():
            connection = assert_grant(connection.id, user_id, run_id, lease, revision)
            connection.status = ConnectionStatus.CONNECTED
            connection.last_sync_at = timezone.now()
            connection.next_sync_at = timezone.now() + timedelta(seconds=settings.SOURCE_SYNC_INTERVAL_SECONDS)
            connection.last_error = ""
            connection.save()
            SyncRun.objects.filter(pk=run_id, lease=lease).update(status="finished", finished_at=timezone.now(), lease=None, next_retry_at=None)
    except (ProviderError, CredentialError) as exc:
        fail_sync(run_id, user_id=user_id, lease=lease, error=exc)
    except Exception:
        fail_sync(run_id, user_id=user_id, lease=lease, error=ProviderError("temporary"))



def run_provider_pages(connection, run, cursor, state, lease, revision, user_id):
    """Checkpoint normalized envelopes only after verifying the active owner/grant."""
    client = client_for(connection.provider)
    try:
        more = False
        # Only Outlook stores attachments while paging, so only it needs the owner id.
        outlook_owner = {"user_id": user_id} if connection.provider == "outlook" else {}
        for _ in range(1 if connection.provider == "slack" else settings.SOURCE_SYNC_PAGES_PER_RUN):
            token = access_token(connection.id, user_id=user_id, revision=revision)
            try:
                envelopes, new_state, more = client.fetch_page(token, state, connection.id, connection.display_name, **outlook_owner)
            except ProviderError as exc:
                if exc.kind != "reauth":
                    raise
                token = access_token(connection.id, user_id=user_id, revision=revision, force_refresh=True)
                envelopes, new_state, more = client.fetch_page(token, state, connection.id, connection.display_name, **outlook_owner)
            with transaction.atomic():
                assert_grant(connection.id, user_id, run.id, lease, revision)
                current = SyncRun.objects.get(pk=run.id)
                for envelope in envelopes:
                    if envelope is None:
                        current.failed_count += 1
                        continue
                    if envelope.connection_id != connection.id or envelope.provider != connection.provider:
                        raise ProviderError("invalid")
                    _, created = ingest_event(envelope, user_id=user_id)
                    current.received_count += 1
                    current.created_count += int(created)
                    current.skipped_count += int(not created)
                current.lease_started_at = timezone.now()
                current.save(update_fields=["received_count", "created_count", "skipped_count", "failed_count", "lease_started_at"])
                state = new_state
                SyncCursor.objects.filter(pk=cursor.id).update(cursor_data=state)
            if not more:
                break
        with transaction.atomic():
            connection = assert_grant(connection.id, user_id, run.id, lease, revision)
            connection.status = ConnectionStatus.CONNECTED
            connection.last_sync_at = timezone.now()
            connection.next_sync_at = timezone.now() + timedelta(seconds=60 if more else settings.SOURCE_SYNC_INTERVAL_SECONDS)
            connection.last_error = ""
            connection.save()
            SyncRun.objects.filter(pk=run.id, lease=lease).update(status="finished", finished_at=timezone.now(), lease=None, next_retry_at=None)
    except (ProviderError, CredentialError) as exc:
        fail_sync(run.id, user_id=user_id, lease=lease, error=exc)
    except Exception:
        fail_sync(run.id, user_id=user_id, lease=lease, error=ProviderError("temporary"))


def load_gmail_attachments(client, fetch, envelope, *, user_id):
    """Fetch collected Gmail attachment bytes and store them; never fail the feed."""
    attachments = []
    for item in envelope.attachments:
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        if meta.get("skipped_reason") or not item.get("external_id"):
            attachments.append(item)
            continue
        try:
            raw = fetch(f"messages/{envelope.external_id}/attachments/{item['external_id']}")
            data = client.decode_attachment(raw)
        except ProviderError as exc:
            if exc.kind in {"rate_limit", "temporary", "reauth"}:
                raise
            attachments.append({**item, "external_id": "", "metadata": {**meta, "skipped_reason": "missing" if exc.kind == "missing" else "invalid_content"}})
            continue
        if len(data) > settings.ATTACHMENT_MAX_BYTES:
            attachments.append({**item, "external_id": "", "metadata": {**meta, "skipped_reason": "too_large"}})
            continue
        stored = store_attachment(user_id=user_id, data=data, mime_type=item["mime_type"])
        if stored is None:
            attachments.append({**item, "external_id": "", "metadata": {**meta, "skipped_reason": "invalid_content"}})
            continue
        attachments.append({**item, **stored, "metadata": {}})
    return replace(envelope, attachments=attachments)


def start_full(fetch):
    profile = fetch("profile")
    if not profile.get("historyId"):
        raise ProviderError("invalid")
    return {"mailbox_scope": INBOX_SCOPE_VERSION, "phase": "full", "base_history": str(profile["historyId"]), "page": "",
            "after": int((timezone.now() - timedelta(days=settings.GMAIL_INITIAL_SYNC_DAYS)).timestamp())}


def fail_sync(run_id, *, user_id, lease, error):
    with transaction.atomic():
        connection_id = SyncRun.objects.values_list("connection_id", flat=True).get(pk=run_id, connection__user_id=user_id)
        connection = SourceConnection.objects.select_for_update().get(pk=connection_id, user_id=user_id)
        run = SyncRun.objects.select_for_update().get(pk=run_id, connection=connection)
        if run.lease != lease or run.status != "started":
            return
        kind = getattr(error, "kind", "configuration")
        retry = kind in {"temporary", "rate_limit"} and run.attempt_count < 5
        wait = max(getattr(error, "retry_after", 300), min(3600, 30 * 2 ** run.attempt_count))
        run.status = "queued" if retry else "failed"
        run.next_retry_at = timezone.now() + timedelta(seconds=wait) if retry else None
        run.finished_at = None if retry else timezone.now()
        run.failed_count += 1
        run.lease = None
        run.error_message = str(error)
        run.save()
        connection.status = ConnectionStatus.ERROR
        connection.last_error = str(error)
        connection.next_sync_at = timezone.now() + timedelta(seconds=wait)
        if kind in {"reauth", "permissions"}:
            connection.authorization_status = AuthorizationStatus.REAUTH_REQUIRED
            connection.next_sync_at = None
        elif kind in {"configuration", "invalid"}:
            connection.next_sync_at = None
        connection.save()


def recover_syncs():
    now = timezone.now()
    from apps.integrations.models import OAuthAttempt
    OAuthAttempt.objects.filter(expires_at__lt=now - timedelta(days=1)).delete()
    # A worker lost after claim is fenced by a new lease on retry.
    stale = SyncRun.objects.filter(status="started", lease_started_at__lt=now - timedelta(seconds=900))
    for run_id, owner in list(stale.values_list("id", "connection__user_id")[:50]):
        with transaction.atomic():
            run = SyncRun.objects.get(pk=run_id)
            SourceConnection.objects.select_for_update().get(pk=run.connection_id, user_id=owner)
            SyncRun.objects.filter(pk=run_id, status="started", lease_started_at__lt=now - timedelta(seconds=900)).update(
                status="queued", lease=None, next_retry_at=now, error_message="Sync worker timed out. Retry scheduled.",
            )
    # A run without next_retry_at was published by queue_sync; only republish it if the message looks lost.
    due = Q(next_retry_at__lte=now) | Q(next_retry_at__isnull=True, started_at__lt=now - timedelta(seconds=600))
    for run_id, owner in list(SyncRun.objects.filter(due, status="queued", connection__user__is_active=True).values_list("id", "connection__user_id")[:50]):
        dispatch_sync(run_id, user_id=owner)
    for connection in SourceConnection.objects.filter(authorization_status=AuthorizationStatus.REVOCATION_PENDING, user__is_active=True, next_sync_at__lte=now)[:20]:
        retry_revocation(connection.id, user_id=connection.user_id)
    for connection in SourceConnection.objects.filter(provider__in=REAL_PROVIDERS, authorization_status=AuthorizationStatus.AUTHORIZED, user__is_active=True, next_sync_at__lte=now)[:50]:
        try:
            queue_sync(connection.id, user_id=connection.user_id)
        except (ProviderError, OAuthCredential.DoesNotExist):
            continue
