"""A separate engine for image attachments: chosen on its own, transcribes, then the text engine extracts."""
import json
from unittest.mock import Mock, patch

import pytest
from cryptography.fernet import Fernet

from apps.ai.engine import IMAGES_OFF, engine_for_user, use_engine
from apps.ai.models import UserAISettings
from apps.ai.providers import engine_status
from apps.ai.providers.llm_common import IMAGE_PROMPT, SYSTEM_PROMPT, LlmApiError
from apps.ai.router import ModelRouter
from tests.test_llm_attachments import bundle, claude_response, deepseek_reply, stored_image

USER_KEY = "sk-test-only-image-key-5678"
PHOTO_TEXT = "Pay the venue deposit by Friday"


@pytest.fixture
def sealed(settings):
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-only-server-key"
    settings.AI_DEEPSEEK_MODEL = "deepseek-flash"
    settings.OPENAI_API_KEY = ""
    settings.ANTHROPIC_API_KEY = ""
    return settings


def openai_reply(payload):
    body = {"choices": [{"message": {"content": json.dumps(payload)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 900, "prompt_tokens_details": {"cached_tokens": 0}, "completion_tokens": 40}}
    return Mock(status_code=200, ok=True, json=Mock(return_value=body))


def task(evidence):
    return {"tasks": [{"title": "Pay the venue deposit", "description": "", "evidence": evidence, "kind": "todo",
                       "due_at": None, "due_date": None, "starts_at": None, "ends_at": None, "source_timezone": "",
                       "time_review": [], "assignee": "", "importance": "", "confidence": 0.95}],
            "ignore_category": "", "suspicious_instructions": False}


class Apis:
    """One stand-in for requests.post, which both HTTP extractors share, answering by URL."""

    def __init__(self, openai=None, deepseek=None):
        self.replies = {"api.openai.com": openai, "api.deepseek.com": deepseek}
        self.calls = {host: [] for host in self.replies}

    def __call__(self, url, **kwargs):
        host = url.split("/")[2]
        self.calls[host].append(kwargs)
        reply = self.replies[host]
        if reply is None:
            raise AssertionError(f"{host} must not be called")
        return reply

    def last(self, host):
        return self.calls[host][-1]


def posting(apis):
    return patch("requests.post", side_effect=apis)


def photo(settings, tmp_path):
    return {"mime_type": "image/png", "local_path": stored_image(settings, tmp_path)["local_path"], "filename": "booking.png"}


def test_the_image_engine_is_chosen_without_switching_the_text_engine(sealed, api_client, demo_user):
    refused = api_client.put("/api/v1/ai/settings/", {"image_provider": "openai"}, format="json")
    assert refused.status_code == 400 and "OpenAI GPT API key" in refused.json()["detail"]

    body = api_client.put("/api/v1/ai/settings/", {"image_provider": "openai", "api_key": USER_KEY}, format="json").json()
    assert (body["provider"], body["image_provider"]) == ("deepseek", "openai")
    assert USER_KEY not in json.dumps(body)
    engine = engine_for_user(demo_user.id)
    assert (engine.provider, engine.image.provider, engine.image.api_key) == ("deepseek", "openai", USER_KEY)
    assert USER_KEY not in repr(engine)
    vision = engine_status(engine)["vision"]
    assert (vision["provider"], vision["separate"], vision["ready"]) == ("openai", True, True)

    api_client.put("/api/v1/ai/settings/", {"image_provider": IMAGES_OFF}, format="json")
    assert engine_for_user(demo_user.id).image.provider == IMAGES_OFF
    api_client.put("/api/v1/ai/settings/", {"image_provider": ""}, format="json")
    assert engine_for_user(demo_user.id).image is None
    assert engine_status(engine_for_user(demo_user.id))["vision"]["provider"] == "deepseek"


@pytest.mark.parametrize("data", [{"image_provider": "gemini"}, {"image_provider": 3}, {}])
def test_invalid_image_engines_are_rejected(sealed, api_client, data):
    assert api_client.put("/api/v1/ai/settings/", data, format="json").status_code == 400


def test_the_same_engine_for_both_reads_images_in_one_call(sealed, api_client, demo_user):
    api_client.put("/api/v1/ai/settings/", {"provider": "deepseek", "image_provider": "deepseek"}, format="json")
    assert engine_for_user(demo_user.id).image is None


def test_a_separate_image_engine_transcribes_and_the_text_engine_extracts(sealed, api_client, demo_user, tmp_path):
    api_client.put("/api/v1/ai/settings/", {"image_provider": "openai", "api_key": USER_KEY}, format="json")
    apis = Apis(openai=openai_reply({"images": [{"text": PHOTO_TEXT}]}), deepseek=deepseek_reply(task(PHOTO_TEXT)))
    with use_engine(engine_for_user(demo_user.id)), posting(apis):
        result, route, provider, model = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="See the photo."))

    sent = apis.last("api.openai.com")
    assert sent["headers"]["Authorization"] == f"Bearer {USER_KEY}"
    assert sent["json"]["messages"][0]["content"] == IMAGE_PROMPT
    assert sent["json"]["messages"][1]["content"][1]["type"] == "image_url"
    assert apis.last("api.deepseek.com")["headers"]["Authorization"] == "Bearer test-only-server-key"
    messages = apis.last("api.deepseek.com")["json"]["messages"]
    # The text engine gets the transcription inside the fence and no image, with the cached prompt unchanged.
    assert messages[0]["content"] == SYSTEM_PROMPT and isinstance(messages[1]["content"], str)
    assert f"[Image 1]\n{PHOTO_TEXT}" in messages[1]["content"]
    assert (route, provider) == ("text", "deepseek")
    assert "image_evidence" in result.tasks[0].review_reasons and result.tasks[0].confidence <= 0.7
    assert result.image_read == {"provider": "openai", "model": "gpt-5-mini",
                                 "usage": {"prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 900, "completion_tokens": 40}}
    assert result.read_attachments["images"] == 1 and "1 image with openai gpt-5-mini" in result.reasoning_summary


def test_text_only_in_the_message_is_not_flagged_as_from_an_image(sealed, api_client, demo_user, tmp_path):
    api_client.put("/api/v1/ai/settings/", {"image_provider": "openai", "api_key": USER_KEY}, format="json")
    apis = Apis(openai=openai_reply({"images": [{"text": "(No text) A floor plan."}]}), deepseek=deepseek_reply(task(PHOTO_TEXT)))
    with use_engine(engine_for_user(demo_user.id)), posting(apis):
        result, *_ = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text=PHOTO_TEXT + "."))
    assert result.tasks and "image_evidence" not in result.tasks[0].review_reasons


def test_an_invented_quote_is_still_dropped_with_a_separate_image_engine(sealed, api_client, demo_user, tmp_path):
    api_client.put("/api/v1/ai/settings/", {"image_provider": "openai", "api_key": USER_KEY}, format="json")
    apis = Apis(openai=openai_reply({"images": [{"text": "Room 204"}]}), deepseek=deepseek_reply(task(PHOTO_TEXT)))
    with use_engine(engine_for_user(demo_user.id)), posting(apis):
        result, *_ = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="See the photo."))
    assert result.tasks == []


def test_claude_can_be_the_image_engine(sealed, api_client, demo_user, tmp_path):
    api_client.put("/api/v1/ai/settings/", {"image_provider": "anthropic", "api_key": USER_KEY}, format="json")
    with use_engine(engine_for_user(demo_user.id)), \
            patch("apps.ai.providers.anthropic_text.anthropic.Anthropic") as client, \
            posting(Apis(deepseek=deepseek_reply(task(PHOTO_TEXT)))):
        client.return_value.beta.messages.create.return_value = claude_response({"images": [{"text": PHOTO_TEXT}]})
        result, *_ = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="See the photo."))
    call = client.return_value.beta.messages.create.call_args.kwargs
    assert call["system"][0]["text"] == IMAGE_PROMPT
    assert call["output_config"]["format"]["schema"]["required"] == ["images"]
    assert call["messages"][0]["content"][1]["type"] == "image"
    assert result.image_read["provider"] == "anthropic" and result.tasks


def test_a_malformed_image_reply_fails_the_message(sealed, api_client, demo_user, tmp_path):
    api_client.put("/api/v1/ai/settings/", {"image_provider": "openai", "api_key": USER_KEY}, format="json")
    with use_engine(engine_for_user(demo_user.id)), posting(Apis(openai=openai_reply({"tasks": []}))):
        with pytest.raises(LlmApiError, match="no usable image text"):
            ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="See the photo."))


def test_images_off_sends_no_image_anywhere(sealed, api_client, demo_user, tmp_path):
    api_client.put("/api/v1/ai/settings/", {"image_provider": IMAGES_OFF}, format="json")
    apis = Apis(deepseek=deepseek_reply({"tasks": []}))
    with use_engine(engine_for_user(demo_user.id)), posting(apis):
        result, *_ = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="See the photo."))
    assert isinstance(apis.last("api.deepseek.com")["json"]["messages"][1]["content"], str)
    assert not result.image_read and "image" not in result.reasoning_summary.lower()


def test_an_image_engine_whose_key_was_removed_skips_images_with_a_note(sealed, api_client, demo_user, tmp_path):
    api_client.put("/api/v1/ai/settings/", {"image_provider": "openai", "api_key": USER_KEY}, format="json")
    api_client.put("/api/v1/ai/settings/", {"image_provider": "openai", "clear_key": True}, format="json")
    assert UserAISettings.objects.get(user=demo_user).image_provider == "openai"
    apis = Apis(deepseek=deepseek_reply({"tasks": []}))
    with use_engine(engine_for_user(demo_user.id)), posting(apis):
        result, *_ = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="See the photo."))
    assert isinstance(apis.last("api.deepseek.com")["json"]["messages"][1]["content"], str)
    assert "Images were not read" in result.reasoning_summary


def test_the_usage_panel_counts_the_image_engine_call(sealed, api_client, demo_user):
    from apps.ai.models import AIRun
    from apps.inbox.services.ingest import ingest_event
    from apps.integrations.services import ensure_demo_connections
    from tests.test_ingest_processing import make_envelope

    raw, _ = ingest_event(make_envelope(ensure_demo_connections(demo_user)[0]), user_id=demo_user.id, enqueue=False)
    tokens = {"prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 1000000, "completion_tokens": 0}
    AIRun.objects.create(raw_item=raw, provider="deepseek", model="deepseek-flash", route="text", status="succeeded",
                         structured_output={"usage": tokens, "image_read": {"provider": "openai", "model": "gpt-5-mini", "usage": tokens}})
    usage = api_client.get("/api/v1/ai/status/").json()["usage"]
    # 1M uncached input tokens: DeepSeek 0.30 plus GPT-5 mini 0.25.
    assert usage["estimated_cost_usd"] == 0.55 and usage["tokens"]["prompt_cache_miss_tokens"] == 2000000


def test_local_ocr_is_offered_only_where_it_is_installed(sealed, api_client, demo_user):
    sealed.AI_VISION_PROVIDER = "placeholder"
    assert api_client.get("/api/v1/ai/settings/").json()["ocr_available"] is False
    refused = api_client.put("/api/v1/ai/settings/", {"image_provider": "ocr"}, format="json")
    assert refused.status_code == 400 and "your own computer" in refused.json()["detail"]
    assert api_client.get("/api/v1/ai/settings/").json()["ocr_status"] == "unavailable"

    sealed.AI_VISION_PROVIDER = "hybrid_ocr"
    body = api_client.put("/api/v1/ai/settings/", {"image_provider": "ocr"}, format="json").json()
    assert (body["provider"], body["image_provider"], body["ocr_available"]) == ("deepseek", "ocr", True)
    vision = engine_status(engine_for_user(demo_user.id))["vision"]
    assert (vision["provider"], vision["kind"], vision["separate"]) == ("ocr", "local", True)

    # Moved to a server without OCR, the choice falls back to the text engine.
    sealed.AI_VISION_PROVIDER = "placeholder"
    assert engine_for_user(demo_user.id).image is None
    assert api_client.get("/api/v1/ai/settings/").json()["image_provider"] == ""


def test_local_ocr_that_is_not_installed_is_reported_and_skipped(sealed, api_client, demo_user, tmp_path, monkeypatch):
    for target in ("apps.ai.engine.ocr_installed", "apps.ai.router.ocr_installed", "apps.ai.providers.ocr_installed"):
        monkeypatch.setattr(target, lambda: False)
    sealed.AI_VISION_PROVIDER = "hybrid_ocr"
    body = api_client.get("/api/v1/ai/settings/").json()
    assert (body["ocr_available"], body["ocr_status"]) == (False, "not_installed")
    refused = api_client.put("/api/v1/ai/settings/", {"image_provider": "ocr"}, format="json")
    assert refused.status_code == 400 and "Install it under Local first" in refused.json()["detail"]

    # A local text engine with OCR configured but not installed still extracts the text and skips the image.
    sealed.AI_TEXT_PROVIDER = "mock"
    api_client.put("/api/v1/ai/settings/", {"image_provider": ""}, format="json")
    UserAISettings.objects.filter(user=demo_user).delete()
    vision = engine_status(engine_for_user(demo_user.id))["vision"]
    assert (vision["label"], vision["ready"]) == ("Not installed", False)
    with use_engine(engine_for_user(demo_user.id)):
        result, route, provider, _ = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="Please send the report by Friday."))
    assert provider == "mock"  # the OCR extractor was never built


def test_local_ocr_reads_images_for_an_api_text_engine(sealed, api_client, demo_user, tmp_path):
    sealed.AI_VISION_PROVIDER = "hybrid_ocr"
    api_client.put("/api/v1/ai/settings/", {"image_provider": "ocr"}, format="json")
    apis = Apis(deepseek=deepseek_reply(task(PHOTO_TEXT)))
    with use_engine(engine_for_user(demo_user.id)), posting(apis), \
            patch("apps.ai.router.ocr_image_texts", return_value=[PHOTO_TEXT]) as ocr:
        result, route, provider, _ = ModelRouter().extract(bundle([photo(sealed, tmp_path)], text="See the photo."))
    assert ocr.called and (route, provider) == ("text", "deepseek")
    content = apis.last("api.deepseek.com")["json"]["messages"][1]["content"]
    assert isinstance(content, str) and f"[Image 1]\n{PHOTO_TEXT}" in content
    assert "image_evidence" in result.tasks[0].review_reasons
    assert result.image_read["provider"] == "ocr" and result.image_read["usage"] == {}


def test_the_usage_panel_splits_text_and_images(sealed, api_client, demo_user):
    from apps.ai.models import AIRun
    from apps.inbox.services.ingest import ingest_event
    from apps.integrations.services import ensure_demo_connections
    from tests.test_ingest_processing import make_envelope

    raw, _ = ingest_event(make_envelope(ensure_demo_connections(demo_user)[0]), user_id=demo_user.id, enqueue=False)
    tokens = {"prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 1000000, "completion_tokens": 0}
    run = {"provider": "deepseek", "model": "deepseek-flash", "route": "text", "status": "succeeded", "raw_item": raw}
    AIRun.objects.create(**run, structured_output={"usage": tokens, "read_attachments": {"images": 2},
                                                   "image_read": {"provider": "openai", "model": "gpt-5-mini", "usage": tokens}})
    AIRun.objects.create(**run, structured_output={"usage": tokens, "read_attachments": {"images": 1}})
    usage = api_client.get("/api/v1/ai/status/").json()["usage"]
    assert usage["text"]["estimated_cost_usd"] == 0.6 and usage["text"]["tokens"]["prompt_cache_miss_tokens"] == 2000000
    assert usage["images"] == {"read": 3, "read_with_text": 1, "estimated_cost_usd": 0.25,
                               "tokens": {"prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 1000000, "completion_tokens": 0}}
    assert usage["estimated_cost_usd"] == 0.85
