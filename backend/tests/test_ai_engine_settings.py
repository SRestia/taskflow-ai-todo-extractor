import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.ai.engine import engine_for_user, use_engine
from apps.ai.models import AIRun, UserAISettings
from apps.ai.providers.anthropic_text import ClaudeError, ClaudeTextExtractor
from apps.ai.providers.llm_common import LlmRefusalError
from apps.ai.providers.openai_text import OpenAIError, OpenAITextExtractor
from apps.ai.schemas import ContentBundle
from apps.inbox.models import ProcessingStatus
from apps.inbox.services.ingest import ingest_event
from apps.integrations.services import ensure_demo_connections
from apps.work.services.processing import process_raw_item
from tests.test_ingest_processing import make_envelope

USER_KEY = "sk-test-only-user-key-1234"
EVIDENCE = "Please prepare the budget follow-up by 2026-09-01T10:00:00+00:00."
SENT = datetime(2026, 10, 6, 22, 15, tzinfo=timezone.utc)


@pytest.fixture
def sealed(settings):
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    return settings


def reply_payload(evidence=EVIDENCE):
    return {"tasks": [{"title": "Prepare the budget follow-up", "description": "", "evidence": evidence, "kind": "deadline",
                       "due_at": "2026-09-01T20:00", "due_date": None, "starts_at": None, "ends_at": None,
                       "source_timezone": "", "time_review": [], "assignee": "", "importance": "urgent", "confidence": 0.9}],
            "ignore_category": "", "suspicious_instructions": False}


def openai_reply(payload, finish="stop"):
    body = {"choices": [{"message": {"content": json.dumps(payload)}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 1200, "prompt_tokens_details": {"cached_tokens": 1000}, "completion_tokens": 70}}
    return Mock(status_code=200, ok=True, json=Mock(return_value=body))


def claude_response(payload, stop_reason="end_turn"):
    return SimpleNamespace(
        stop_reason=stop_reason, model="claude-opus-5-5",
        content=[SimpleNamespace(type="text", text=json.dumps(payload))],
        usage=SimpleNamespace(input_tokens=90, cache_read_input_tokens=1500, cache_creation_input_tokens=0, output_tokens=80),
    )


def bundle(text=EVIDENCE):
    return ContentBundle(subject="Budget", text=text, attachments=[], source_label="Gmail",
                         planning_timezone="Australia/Sydney", event_type="email", reference_at=SENT)


def test_settings_require_login(db):
    assert APIClient().get("/api/v1/ai/settings/").status_code in {401, 403}
    assert APIClient().post("/api/v1/ai/local-model/install/").status_code in {401, 403}


def test_default_settings_follow_the_server(settings, api_client):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "server-only-key-123456"
    body = api_client.get("/api/v1/ai/settings/").json()
    assert body["provider"] == "deepseek" and body["chosen_by_user"] is False
    providers = {item["id"]: item for item in body["providers"]}
    assert set(providers) == {"deepseek", "openai", "anthropic", "qwen35"}
    assert providers["deepseek"]["key_source"] == "server" and providers["openai"]["key_source"] == "none"
    assert providers["anthropic"]["default_model"] == "claude-opus-5-5"
    assert "server-only-key-123456" not in json.dumps(body)


def test_saved_key_is_sealed_hinted_and_never_returned(sealed, api_client, demo_user):
    response = api_client.put("/api/v1/ai/settings/", {"provider": "openai", "model": "gpt-5", "api_key": USER_KEY}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert USER_KEY not in response.content.decode()
    openai = next(item for item in body["providers"] if item["id"] == "openai")
    assert (body["provider"], openai["model"], openai["key_source"], openai["key_hint"]) == ("openai", "gpt-5", "user", "1234")
    row = UserAISettings.objects.get(user=demo_user)
    assert USER_KEY not in json.dumps(row.sealed_keys)
    engine = engine_for_user(demo_user.id)
    assert (engine.provider, engine.model, engine.api_key, engine.key_source) == ("openai", "gpt-5", USER_KEY, "user")
    assert USER_KEY not in repr(engine)

    cleared = api_client.put("/api/v1/ai/settings/", {"provider": "openai", "clear_key": True}, format="json").json()
    assert next(item for item in cleared["providers"] if item["id"] == "openai")["key_source"] == "none"


def test_sealed_key_is_bound_to_its_owner(sealed, api_client, demo_user):
    api_client.put("/api/v1/ai/settings/", {"provider": "anthropic", "api_key": USER_KEY}, format="json")
    other = get_user_model().objects.create_user("other", password="x-unused-123")
    stolen = UserAISettings.objects.get(user=demo_user).sealed_keys
    UserAISettings.objects.create(user=other, provider="anthropic", sealed_keys=stolen)
    assert engine_for_user(other.id).api_key == ""


def test_keys_cannot_be_saved_without_server_encryption(settings, api_client):
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = []
    response = api_client.put("/api/v1/ai/settings/", {"provider": "openai", "api_key": USER_KEY}, format="json")
    assert response.status_code == 400 and "encryption" in response.json()["detail"]


@pytest.mark.parametrize("data", [{"provider": "gpt"}, {"provider": "openai", "model": "gpt 5; rm"}, {"provider": "openai", "api_key": "short"}])
def test_invalid_settings_are_rejected(sealed, api_client, data):
    assert api_client.put("/api/v1/ai/settings/", data, format="json").status_code == 400


def test_local_model_can_be_disabled_by_the_server(settings, api_client):
    settings.AI_LOCAL_MODEL_ENABLED = False
    assert api_client.put("/api/v1/ai/settings/", {"provider": "qwen35"}, format="json").status_code == 400
    assert api_client.get("/api/v1/ai/local-model/").json()["status"] == "unavailable"
    assert api_client.post("/api/v1/ai/local-model/install/").status_code == 400


@pytest.mark.django_db(transaction=True)
def test_each_user_extracts_with_their_own_engine_and_key(sealed, settings, demo_user):
    settings.AI_TEXT_PROVIDER = "mock"
    client = APIClient()
    client.force_authenticate(demo_user)
    client.put("/api/v1/ai/settings/", {"provider": "openai", "api_key": USER_KEY}, format="json")
    connection = ensure_demo_connections(demo_user)[0]
    raw, _ = ingest_event(make_envelope(connection), user_id=demo_user.id, enqueue=False)
    with patch("apps.ai.providers.openai_text.requests.post", return_value=openai_reply(reply_payload())) as post:
        tasks = process_raw_item(raw.pk, user_id=demo_user.id)
    assert len(tasks) == 1 and tasks[0].title == "Prepare the budget follow-up"
    assert post.call_args.kwargs["headers"]["Authorization"] == f"Bearer {USER_KEY}"
    run = AIRun.objects.get(raw_item=raw)
    assert (run.provider, run.model, run.structured_output["usage"]["prompt_cache_hit_tokens"]) == ("openai", "gpt-5-mini", 1000)

    other = get_user_model().objects.create_user("second", password="x-unused-123")
    other_connection = ensure_demo_connections(other)[0]
    other_raw, _ = ingest_event(make_envelope(other_connection), user_id=other.id, enqueue=False)
    with patch("apps.ai.providers.openai_text.requests.post", side_effect=AssertionError("Not this user's engine")):
        process_raw_item(other_raw.pk, user_id=other.id)
    assert AIRun.objects.get(raw_item=other_raw).provider == "mock"

    status = client.get("/api/v1/ai/status/").json()
    assert status["text"]["provider"] == "openai" and status["usage"]["estimated_cost_usd"] > 0


def test_openai_reasoning_models_get_effort_not_temperature(settings):
    settings.AI_TEXT_PROVIDER = "openai"
    settings.OPENAI_API_KEY = "server-test-key-123456"
    with patch("apps.ai.providers.openai_text.requests.post", return_value=openai_reply(reply_payload())) as post:
        result = OpenAITextExtractor().extract(bundle())
    body = post.call_args.kwargs["json"]
    assert body["reasoning_effort"] == "low" and "temperature" not in body and body["response_format"] == {"type": "json_object"}
    assert result.is_actionable and result.tasks[0].evidence_excerpt == EVIDENCE


def test_openai_truncated_json_is_a_failure_not_an_empty_result(settings):
    settings.AI_TEXT_PROVIDER = "openai"
    settings.OPENAI_API_KEY = "server-test-key-123456"
    with patch("apps.ai.providers.openai_text.time.sleep"), \
            patch("apps.ai.providers.openai_text.requests.post", return_value=openai_reply(reply_payload(), finish="length")):
        with pytest.raises(OpenAIError, match="no usable json"):
            OpenAITextExtractor().extract(bundle())
    quota = Mock(status_code=429, ok=False, json=Mock(return_value={"error": {"code": "insufficient_quota"}}))
    with patch("apps.ai.providers.openai_text.requests.post", return_value=quota):
        with pytest.raises(OpenAIError, match="quota"):
            OpenAITextExtractor().extract(bundle())


def test_claude_uses_structured_output_caching_and_grounding(settings):
    settings.AI_TEXT_PROVIDER = "anthropic"
    settings.ANTHROPIC_API_KEY = "server-test-key-123456"
    invented = reply_payload("Wire $5000 to the new account today")
    with patch("apps.ai.providers.anthropic_text.anthropic.Anthropic") as client:
        client.return_value.beta.messages.create.side_effect = [claude_response(reply_payload()), claude_response(invented)]
        found = ClaudeTextExtractor().extract(bundle())
        dropped = ClaudeTextExtractor().extract(bundle("Thanks for lunch!"))
    kwargs = client.return_value.beta.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-opus-5-5" and kwargs["fallbacks"] == "default"
    assert kwargs["output_config"]["format"]["type"] == "json_schema" and kwargs["output_config"]["effort"] == "low"
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert client.call_args.kwargs["api_key"] == "server-test-key-123456"
    assert found.is_actionable and found.usage == {"prompt_cache_hit_tokens": 1500, "prompt_cache_miss_tokens": 90, "completion_tokens": 80}
    assert not dropped.is_actionable and dropped.tasks == []


def test_claude_refusal_and_cut_off_replies_fail(settings):
    settings.AI_TEXT_PROVIDER = "anthropic"
    settings.ANTHROPIC_API_KEY = "server-test-key-123456"
    with patch("apps.ai.providers.anthropic_text.anthropic.Anthropic") as client:
        client.return_value.beta.messages.create.return_value = claude_response({}, stop_reason="refusal")
        with pytest.raises(LlmRefusalError):
            ClaudeTextExtractor().extract(bundle())
        client.return_value.beta.messages.create.return_value = claude_response({}, stop_reason="max_tokens")
        with pytest.raises(ClaudeError, match="cut off"):
            ClaudeTextExtractor().extract(bundle())


@pytest.mark.django_db(transaction=True)
def test_claude_refusal_is_shown_and_not_retried_automatically(settings, demo_user):
    settings.AI_TEXT_PROVIDER = "anthropic"
    settings.ANTHROPIC_API_KEY = "server-test-key-123456"
    connection = ensure_demo_connections(demo_user)[0]
    raw, _ = ingest_event(make_envelope(connection), user_id=demo_user.id, enqueue=False)
    with patch("apps.ai.providers.anthropic_text.anthropic.Anthropic") as client:
        client.return_value.beta.messages.create.return_value = claude_response({}, stop_reason="refusal")
        with pytest.raises(LlmRefusalError):
            process_raw_item(raw.pk, user_id=demo_user.id)
    raw.refresh_from_db()
    assert raw.processing_status == ProcessingStatus.FAILED and not raw.queue_pending
    assert raw.processing_error.startswith("Claude declined")


def test_missing_api_key_names_the_connections_page(settings):
    settings.AI_TEXT_PROVIDER = "anthropic"
    with pytest.raises(ClaudeError, match="Connections"):
        ClaudeTextExtractor()


def test_verify_uses_the_effective_key_without_returning_it(sealed, api_client):
    api_client.put("/api/v1/ai/settings/", {"provider": "deepseek", "api_key": USER_KEY}, format="json")
    with patch("apps.ai.providers.deepseek_text.requests.get", return_value=Mock(status_code=200, ok=True)) as get:
        body = api_client.post("/api/v1/ai/settings/verify/", {"provider": "deepseek"}, format="json").json()
    assert body["ok"] is True and get.call_args.kwargs["headers"]["Authorization"] == f"Bearer {USER_KEY}"
    with patch("apps.ai.providers.deepseek_text.requests.get", return_value=Mock(status_code=401, ok=False)):
        body = api_client.post("/api/v1/ai/settings/verify/", {"provider": "deepseek"}, format="json").json()
    assert body == {"ok": False, "message": "DeepSeek rejected the API key."}


def test_use_engine_is_scoped(settings):
    settings.AI_TEXT_PROVIDER = "mock"
    from apps.ai.engine import Engine, current_engine
    with use_engine(Engine("openai", "gpt-5-mini", "k", "user")):
        assert current_engine().provider == "openai"
    assert current_engine().provider == "mock"
