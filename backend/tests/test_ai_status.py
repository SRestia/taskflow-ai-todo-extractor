import pytest
from rest_framework.test import APIClient

from apps.ai.models import AIRun
from apps.inbox.services.ingest import ingest_event
from tests.test_ingest_processing import make_envelope


def test_ai_status_requires_login(db):
    assert APIClient().get("/api/v1/ai/status/").status_code in {401, 403}


def test_ai_status_reports_api_engine_and_usage_without_secrets(settings, demo_connections, api_client):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.AI_DEEPSEEK_MODEL = "deepseek-flash"
    settings.DEEPSEEK_API_KEY = "test-only-secret"
    connection = demo_connections[0]
    raw, _ = ingest_event(make_envelope(connection), user_id=connection.user_id, enqueue=False)
    AIRun.objects.create(raw_item=raw, provider="deepseek", model="deepseek-flash", route="text", status="succeeded",
                         structured_output={"usage": {"prompt_cache_hit_tokens": 900, "prompt_cache_miss_tokens": 100, "completion_tokens": 50}})
    AIRun.objects.create(raw_item=raw, provider="pending", model="pending", route="mock", status="failed",
                         error_message="Attempt timed out; processing can be retried.")
    response = api_client.get("/api/v1/ai/status/")
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == {"provider": "deepseek", "label": "DeepSeek", "kind": "api", "model": "deepseek-flash",
                            "host": "api.deepseek.com", "ready": True, "judges_relevance": True}
    assert body["usage"]["runs"] == 1 and body["usage"]["failed"] == 0 and body["usage"]["cache_hit_rate"] == 0.9
    assert body["usage"]["estimated_cost_usd"] > 0
    assert "test-only-secret" not in response.content.decode()


@pytest.mark.parametrize("provider,kind,judges", [("gliner", "local", False), ("mock", "local", False)])
def test_ai_status_reports_local_engines(settings, api_client, provider, kind, judges):
    settings.AI_TEXT_PROVIDER = provider
    body = api_client.get("/api/v1/ai/status/").json()
    assert (body["text"]["kind"], body["text"]["judges_relevance"], body["text"]["ready"]) == (kind, judges, True)
    assert body["usage"]["runs"] == 0 and body["usage"]["cache_hit_rate"] is None


def test_ai_status_flags_missing_api_key(settings, api_client):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = ""
    assert api_client.get("/api/v1/ai/status/").json()["text"]["ready"] is False


def test_reset_restarts_statistics_without_deleting_runs(settings, demo_connections, api_client):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-only-secret"
    connection = demo_connections[0]
    raw, _ = ingest_event(make_envelope(connection), user_id=connection.user_id, enqueue=False)
    AIRun.objects.create(raw_item=raw, provider="deepseek", model="deepseek-flash", route="text", status="succeeded",
                         structured_output={"usage": {"prompt_cache_hit_tokens": 100, "prompt_cache_miss_tokens": 900, "completion_tokens": 10}})
    assert api_client.get("/api/v1/ai/status/").json()["usage"]["runs"] == 1
    body = api_client.post("/api/v1/ai/status/reset/").json()
    assert body["usage"]["runs"] == 0 and body["usage"]["cache_hit_rate"] is None and body["usage"]["reset_at"]
    assert AIRun.objects.filter(raw_item=raw).count() == 1


@pytest.mark.parametrize("available", [True, False])
def test_ai_status_uses_qwen_availability(settings, api_client, monkeypatch, available):
    settings.AI_TEXT_PROVIDER = "qwen35"
    settings.AI_QWEN_BACKEND = "llamacpp"
    monkeypatch.setattr("apps.ai.providers.qwen_text.qwen_ready", lambda: available)
    body = api_client.get("/api/v1/ai/status/").json()
    assert body["text"]["ready"] is available
    assert body["text"]["provider"] == "qwen35"


def test_failures_a_retry_recovered_are_not_counted(settings, demo_connections, api_client):
    from apps.inbox.models import ProcessingStatus, RawItem

    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-only-secret"
    connection = demo_connections[0]
    raw, _ = ingest_event(make_envelope(connection), user_id=connection.user_id, enqueue=False)
    for _ in range(2):
        AIRun.objects.create(raw_item=raw, provider="deepseek", model="deepseek-flash", route="text", status="failed",
                             error_message="DeepSeek is selected but its API key is not configured.")
    AIRun.objects.create(raw_item=raw, provider="deepseek", model="deepseek-flash", route="text", status="succeeded", structured_output={})
    RawItem.objects.filter(pk=raw.pk).update(processing_status=ProcessingStatus.IGNORED)
    usage = api_client.get("/api/v1/ai/status/").json()["usage"]
    assert (usage["runs"], usage["failed"], usage["last_failure"]) == (1, 0, None)

    RawItem.objects.filter(pk=raw.pk).update(processing_status=ProcessingStatus.FAILED)
    usage = api_client.get("/api/v1/ai/status/").json()["usage"]
    assert usage["failed"] == 1 and usage["last_failure"]["message"].startswith("DeepSeek is selected")
