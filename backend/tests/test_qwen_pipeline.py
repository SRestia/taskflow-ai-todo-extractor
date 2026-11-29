"""Provider output through authenticated ingestion, evidence and calendar persistence."""
import json
from uuid import uuid4

import pytest

from apps.ai.models import AIRun
from apps.ai.providers import qwen_text
from apps.inbox.models import RawItem
from apps.work.models import DuplicateCandidate, Task, TaskEvidence, TimeBlock

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def qwen_pipeline(settings):
    settings.AI_TEXT_PROVIDER = "qwen35"
    settings.AI_QWEN_BACKEND = "llamacpp"
    settings.CELERY_TASK_ALWAYS_EAGER = True


def import_payload(text, request_id=None):
    return {"source_type": "email", "subject": "Synthetic pipeline regression", "content": text,
            "content_format": "text", "request_id": str(request_id or uuid4())}


def stub_output(monkeypatch, tasks):
    monkeypatch.setattr(qwen_text, "_generate", lambda *_: json.dumps({"tasks": tasks}, ensure_ascii=False))


def test_chinese_deadlines_and_evidence_survive_ingestion_and_replay(qwen_pipeline, api_client, monkeypatch):
    text = "小王，请在2026年10月16日下午5点前提交预算报告。另外，请在2026年10月19日上午10点前发送上线检查清单。"
    stub_output(monkeypatch, [
        {"title": "Submit budget report", "evidence": "提交预算报告", "assignee": "小王"},
        {"title": "Send checklist", "evidence": "发送上线检查清单", "assignee": "小王"},
    ])
    payload = import_payload(text)
    response = api_client.post("/api/v1/import/text/", payload, format="json")
    assert response.status_code == 201, response.data
    raw_id = response.data["raw_item_id"]
    assert response.data["processing_status"] == "processed"
    assert [task["due_at"] for task in response.data["tasks"]] == ["2026-10-16T06:00:00Z", "2026-10-18T23:00:00Z"]
    assert TimeBlock.objects.count() == 0  # deadlines occupy no calendar interval
    assert all(e.raw_item_id == raw_id and e.excerpt in text for e in TaskEvidence.objects.all())
    repeated = api_client.post("/api/v1/import/text/", payload, format="json")
    assert repeated.data["raw_item_id"] == raw_id and not repeated.data["created"]
    assert (RawItem.objects.count(), Task.objects.count(), TaskEvidence.objects.count(), AIRun.objects.count()) == (1, 2, 2, 1)
    distinct = api_client.post("/api/v1/import/text/", import_payload(text), format="json")
    assert distinct.data["raw_item_id"] != raw_id
    assert (RawItem.objects.count(), Task.objects.count(), TaskEvidence.objects.count()) == (2, 4, 4)
    assert DuplicateCandidate.objects.filter(status="pending").count() == 2
    for raw in RawItem.objects.all():
        assert raw.task_evidence.count() == 2


def test_complete_qwen_meeting_reaches_calendar_and_incomplete_one_requires_review(qwen_pipeline, api_client, monkeypatch):
    complete = "Please attend the meeting on 15 October 2026 from 10am to 11am Sydney time."
    stub_output(monkeypatch, [{"title": "Attend project meeting", "evidence": complete}])
    result = api_client.post("/api/v1/import/text/", import_payload(complete), format="json")
    assert result.status_code == 201, result.data
    block = TimeBlock.objects.get()
    assert block.starts_at.isoformat() == "2026-10-14T23:00:00+00:00"
    assert block.ends_at.isoformat() == "2026-10-15T00:00:00+00:00"
    calendar = api_client.get("/api/v1/calendar/", {"start": "2026-10-14T00:00:00Z", "end": "2026-10-16T00:00:00Z"})
    assert calendar.status_code == 200
    assert len(calendar.data["time_blocks"]) == 1 and not calendar.data["due_tasks"]
    incomplete = "Please attend the meeting on 17 October 2026 at 10am Sydney time."
    stub_output(monkeypatch, [{"title": "Attend later meeting", "evidence": incomplete}])
    result = api_client.post("/api/v1/import/text/", import_payload(incomplete), format="json")
    task = result.data["tasks"][0]
    assert task["status"] == "needs_review" and "missing_meeting_end" in task["review_reasons"]
    assert task["starts_at"] is task["ends_at"] is None
    assert TimeBlock.objects.count() == 1
