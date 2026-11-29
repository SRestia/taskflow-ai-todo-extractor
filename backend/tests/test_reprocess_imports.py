from dataclasses import replace
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command

from apps.ai.schemas import ExtractionResult, TaskCandidate
from apps.audit.models import AuditEvent
from apps.inbox.models import RawItem
from apps.inbox.services.ingest import ingest_event
from apps.work.models import Task
from apps.work.services.processing import process_raw_item
from tests.test_ingest_processing import make_envelope

CANDIDATE = TaskCandidate(title="Send the budget", description="", assignee="", due_at=None, starts_at=None, ends_at=None,
                          priority="normal", confidence=0.9, evidence_excerpt="Please prepare the budget follow-up")
FOUND = (ExtractionResult(True, [CANDIDATE], "DeepSeek found 1 task(s)"), "text", "deepseek", "deepseek-flash")
NOTHING = (ExtractionResult(False, [], "No actionable task"), "text", "mock", "mock")


def test_reprocess_dry_run_writes_nothing_and_apply_spares_dismissed(demo_connections):
    connection = demo_connections[0]
    user_id = connection.user_id
    dismissed_source, _ = ingest_event(make_envelope(connection), user_id=user_id, enqueue=False)
    process_raw_item(dismissed_source.pk, user_id=user_id)
    Task.objects.filter(user_id=user_id).update(status="dismissed")
    ignored, _ = ingest_event(replace(make_envelope(connection), event_id="evt-ignored", external_id="ignored"), user_id=user_id, enqueue=False)
    with patch("apps.work.services.processing.ModelRouter.extract", return_value=NOTHING):
        process_raw_item(ignored.pk, user_id=user_id)
    assert RawItem.objects.get(pk=ignored.pk).processing_status == "ignored"

    with patch("apps.ai.router.ModelRouter.extract", return_value=FOUND):
        out = StringIO()
        call_command("reprocess_imports", user_id=user_id, stdout=out)
        assert "would_create=1" in out.getvalue() and Task.objects.filter(status__in=["todo", "needs_review"]).count() == 0
        call_command("reprocess_imports", user_id=user_id, apply=True, stdout=StringIO())

    assert RawItem.objects.get(pk=ignored.pk).processing_status == "processed"
    assert list(Task.objects.filter(user_id=user_id).exclude(status="dismissed").values_list("title", flat=True)) == ["Send the budget"]
    assert Task.objects.filter(user_id=user_id, status="dismissed", evidence__raw_item=dismissed_source).exists()
    assert not Task.objects.filter(evidence__raw_item=dismissed_source).exclude(status="dismissed").exists()
    assert AuditEvent.objects.filter(action="raw_item_reprocessed", entity_id=str(ignored.pk)).count() == 1
