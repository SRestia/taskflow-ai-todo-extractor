"""Real PostgreSQL row locks and four workers; only provider HTTP is simulated."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import threading
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.utils import timezone
import pytest
import requests

from apps.ai.models import AIRun
from apps.ai.transcripts import TranscriptLimitError
from apps.inbox.models import RawItem
from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.ingest import ingest_event
from apps.integrations.models import OAuthCredential, SourceConnection, SyncRun
from apps.integrations.providers.registry import REAL_PROVIDERS, required_scopes
from apps.integrations.providers.errors import ProviderError
from apps.integrations.security import seal
from apps.integrations.services import get_provider_connection
from apps.integrations.sync import queue_sync, run_sync
from apps.work.models import Task, TaskEvidence
from apps.work.services.processing import process_raw_item


@pytest.fixture
def concurrent_sources(settings, monkeypatch):
    assert connection.vendor == "postgresql", "Concurrency acceptance requires PostgreSQL row locks."
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.AI_TEXT_PROVIDER = "mock"
    settings.SOURCE_SYNC_PAGES_PER_RUN = 5
    # Sync jobs are claimed explicitly by the worker pool; ingestion/extraction
    # still follows the real eager Celery path with the per-owner task lock.
    monkeypatch.setattr("apps.integrations.sync.dispatch_sync", lambda *args, **kwargs: None)
    owner = get_user_model().objects.create_user(username="concurrent-source-owner")
    accounts = []
    for provider in REAL_PROVIDERS:
        account = get_provider_connection(owner, provider, "test-" + provider,
            account_namespace="workspace" if provider in {"outlook", "slack"} else "")
        account.authorization_status = "authorized"
        account.save()
        OAuthCredential.objects.create(connection=account,
            encrypted_tokens=seal({"access_token": "test-access", "refresh_token": "test-refresh"}, connection=account),
            expires_at=timezone.now() + timedelta(hours=1), scopes=list(required_scopes(provider)))
        accounts.append(account)
    return owner, accounts


def db_thread(callback, *args):
    # Each worker owns a separate PostgreSQL session; do not leak connections
    # into pytest's final database flush, even when an assertion fails.
    connections.close_all()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = '20s'")
            cursor.execute("SET lock_timeout = '15s'")
        return callback(*args)
    finally:
        connections.close_all()


def queue_concurrently(owner, accounts):
    # Each new polling batch occurs after its scheduling interval, without a
    # wall-clock sleep. In-batch duplicate delivery is still genuinely parallel.
    SourceConnection.objects.filter(pk__in=[account.pk for account in accounts]).update(next_sync_at=timezone.now() - timedelta(seconds=1))
    barrier = threading.Barrier(8)

    def enqueue(account_id):
        barrier.wait(timeout=15)
        return queue_sync(account_id, user_id=owner.pk).pk

    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = [pool.submit(db_thread, enqueue, account.pk) for account in accounts for _ in range(2)]
        ids = [job.result(timeout=40) for job in jobs]
    assert len(set(ids)) == 4
    assert SyncRun.objects.filter(status__in=["queued", "started"]).count() == 4
    for account in accounts:
        assert SyncRun.objects.filter(connection=account, status__in=["queued", "started"]).count() == 1
    return sorted(set(ids))


def simulated_http(monkeypatch, *, generation=1, fail_slack=False):
    barrier = threading.Barrier(4)
    local = threading.local()
    seen_threads = set()
    seen_lock = threading.Lock()

    def response(data, *, status=200, text=False):
        value = requests.Response()
        value.status_code = status
        value._content = data.encode() if text else json.dumps(data).encode()
        value._content_consumed = True
        value.headers["Content-Type"] = "text/vtt" if text else "application/json"
        return value

    def request(_session, method, url, **kwargs):
        if not getattr(local, "entered", False):
            local.entered = True
            with seen_lock:
                seen_threads.add(threading.get_ident())
            barrier.wait(timeout=15)  # All four workers have claimed a run.
        path = urlsplit(url).path
        item_id = f"item-{generation}"
        spoken = f"Please send the provider report version {generation}."
        if url.startswith("https://gmail.googleapis.com/"):
            if path.endswith("/profile"):
                return response({"historyId": "1"})
            if path.endswith("/messages"):
                return response({"messages": [{"id": item_id}]})
            if path.endswith("/history"):
                return response({"historyId": str(generation + 1), "history": [{"messagesAdded": [{"message": {"id": item_id}}]}]})
            return response({"id": item_id, "labelIds": ["INBOX"], "internalDate": "1791248400000", "payload": {"mimeType": "text/plain",
                "headers": [{"name": "From", "value": "QA <qa@example.invalid>"}, {"name": "Subject", "value": "Google action"}],
                "body": {"data": base64.urlsafe_b64encode(spoken.encode()).decode()}}})
        if url.startswith("https://graph.microsoft.com/"):
            return response({"value": [{"id": item_id, "receivedDateTime": "2026-10-06T09:00:00Z", "subject": "Outlook action",
                "body": {"contentType": "text", "content": spoken}}]})
        if url.startswith("https://slack.com/api/"):
            if fail_slack:
                return response({"ok": False, "error": "missing_scope"})
            if path.endswith("users.conversations"):
                return response({"ok": True, "channels": [{"id": "C1", "name": "qa"}], "response_metadata": {}})
            return response({"ok": True, "messages": [{"type": "message", "ts": f"1791248400.00000{generation}", "user": "U1", "text": spoken}], "response_metadata": {}})
        if url.startswith("https://api.zoom.us/"):
            if path.endswith("/meetings"):
                return response({"meetings": [], "next_page_token": ""})
            return response({"meetings": [{"id": 12345, "start_time": "2026-10-06T09:00:00Z", "topic": "QA discussion",
                "recording_files": [{"id": item_id, "recording_type": "audio_transcript", "status": "completed", "file_extension": "VTT",
                                     "download_url": "https://zoom.us/rec/download/test-vtt"}]}], "next_page_token": ""})
        if url == "https://zoom.us/rec/download/test-vtt":
            return response(f"WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\nAlice: {spoken}\n", text=True)
        raise AssertionError("Unexpected provider endpoint; real network is forbidden.")

    monkeypatch.setattr(requests.Session, "request", request)
    return seen_threads


def execute_workers(owner, run_ids):
    def execute(run_id):
        run_sync(run_id, user_id=owner.pk)
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(db_thread, execute, run_id) for run_id in run_ids]
        for job in jobs:
            job.result(timeout=45)


@pytest.mark.django_db(transaction=True)
def test_four_real_provider_adapters_concurrent_ingestion_and_redelivery(concurrent_sources, monkeypatch):
    owner, accounts = concurrent_sources
    ids = queue_concurrently(owner, accounts)
    workers = simulated_http(monkeypatch)
    execute_workers(owner, ids)
    assert len(workers) == 4
    assert SyncRun.objects.filter(pk__in=ids, status="finished").count() == 4
    assert RawItem.objects.filter(processing_status="processed").count() == 4
    assert Task.objects.filter(user=owner).count() == 4
    assert TaskEvidence.objects.count() == 4
    assert set(TaskEvidence.objects.values_list("raw_item__connection__provider", flat=True)) == set(REAL_PROVIDERS)
    assert AIRun.objects.filter(status="succeeded").count() == 4
    assert AIRun.objects.get(raw_item__connection__provider="zoom").structured_output["reasoning_summary"].startswith("Extractive transcript summary")

    # Broker re-delivery of already completed runs cannot execute them again.
    execute_workers(owner, ids * 2)
    assert Task.objects.count() == RawItem.objects.count() == 4
    assert AIRun.objects.count() == 4

    ids = queue_concurrently(owner, accounts)
    simulated_http(monkeypatch)
    execute_workers(owner, ids)
    assert SyncRun.objects.filter(pk__in=ids, status="finished", skipped_count=1).exclude(connection__provider="zoom").count() == 3
    # A completed Zoom transcript file is not downloaded again while it stays in the window.
    assert SyncRun.objects.filter(pk__in=ids, status="finished", received_count=0, connection__provider="zoom").count() == 1
    assert Task.objects.count() == RawItem.objects.count() == AIRun.objects.count() == 4

    # Three sources ingest genuinely new data while Slack loses permission.
    ids = queue_concurrently(owner, accounts)
    simulated_http(monkeypatch, generation=2, fail_slack=True)
    execute_workers(owner, ids)
    assert SyncRun.objects.filter(pk__in=ids, status="finished").count() == 3
    assert SyncRun.objects.filter(pk__in=ids, status="failed", connection__provider="slack").count() == 1
    assert SourceConnection.objects.get(provider="slack").authorization_status == "reauth_required"
    assert SourceConnection.objects.exclude(provider="slack").filter(authorization_status="authorized").count() == 3
    assert Task.objects.count() == RawItem.objects.count() == AIRun.objects.count() == 7
    assert not TaskEvidence.objects.exclude(task__user_id=owner.pk, raw_item__connection__user_id=owner.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_transcript_limit_is_persisted_and_never_saves_partial_tasks(concurrent_sources):
    owner, accounts = concurrent_sources
    zoom = next(account for account in accounts if account.provider == "zoom")
    event = EventEnvelope(event_id="zoom:oversized-cue", provider="zoom", connection_id=zoom.pk,
        event_type="meeting_transcript", external_id="oversized", conversation_id="meeting", occurred_at=timezone.now(),
        author={"name": "Alice"}, recipients=[], subject="Source metadata only",
        text="WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\nAlice: Please send the slides.\n\n2\n00:00:04.000 --> 00:00:06.000\n" + "x" * 1201,
        raw_payload={"source_kind": "cloud_transcript"})
    item, created = ingest_event(event, user_id=owner.pk, enqueue=False)
    assert created
    with pytest.raises(TranscriptLimitError, match="1200-character") as failure:
        process_raw_item(item.pk, user_id=owner.pk)
    item.refresh_from_db()
    assert item.processing_status == "failed"
    assert item.error_stage == "extraction"
    assert item.processing_error == str(failure.value)
    assert "no partial tasks were saved" in item.processing_error
    assert item.text == event.text  # Source remains intact for correction/retry.
    ai_run = AIRun.objects.get(raw_item=item)
    assert ai_run.status == "failed" and ai_run.error_message == item.processing_error
    assert not Task.objects.exists()
    assert not TaskEvidence.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_slack_manual_resync_is_throttled_and_batch_fetches_one_page(concurrent_sources, monkeypatch):
    from apps.integrations.providers.slack.slack import SlackClient

    owner, accounts = concurrent_sources
    slack = next(account for account in accounts if account.provider == "slack")
    pages = []

    def page(_self, token, state, connection_id, account_email):
        pages.append(dict(state))
        return [], {"page": "next-history-page"}, True

    monkeypatch.setattr(SlackClient, "fetch_page", page)
    run = queue_sync(slack.pk, user_id=owner.pk)
    run_sync(run.pk, user_id=owner.pk)
    run.refresh_from_db()
    slack.refresh_from_db()
    assert run.status == "finished"
    assert len(pages) == 1  # SOURCE_SYNC_PAGES_PER_RUN=5 must not override Slack.
    assert slack.next_sync_at > timezone.now() + timedelta(seconds=50)
    assert SyncRun.objects.filter(connection=slack).count() == 1
    with pytest.raises(ProviderError) as failure:
        queue_sync(slack.pk, user_id=owner.pk)
    assert failure.value.kind == "rate_limit"
    assert SyncRun.objects.filter(connection=slack).count() == 1
    assert len(pages) == 1

    SourceConnection.objects.filter(pk=slack.pk).update(next_sync_at=timezone.now() - timedelta(seconds=1))
    next_run = queue_sync(slack.pk, user_id=owner.pk)
    run_sync(next_run.pk, user_id=owner.pk)
    assert len(pages) == 2
    assert pages[-1] == {"page": "next-history-page"}
