import base64
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from apps.ai.providers.anthropic_text import ClaudeTextExtractor
from apps.ai.providers.deepseek_text import DeepSeekTextExtractor
from apps.ai.providers.llm_common import attachment_images
from apps.ai.providers.openai_text import OpenAITextExtractor
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle
from apps.inbox.services.attachments import store_attachment
from tests.test_attachments import minimal_pdf

SENT = datetime(2026, 10, 6, 22, 15, tzinfo=timezone.utc)
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 16


def bundle(attachments, text="Look at the attachment"):
    return ContentBundle(subject="Attachment", text=text, attachments=attachments, source_label="Gmail",
                         planning_timezone="Australia/Sydney", event_type="email", reference_at=SENT)


def deepseek_reply(payload):
    body = {"choices": [{"message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_cache_hit_tokens": 100, "prompt_cache_miss_tokens": 10, "completion_tokens": 5}}
    return Mock(status_code=200, ok=True, json=Mock(return_value=body))


def openai_reply(payload):
    body = {"choices": [{"message": {"content": json.dumps(payload)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 0}, "completion_tokens": 5}}
    return Mock(status_code=200, ok=True, json=Mock(return_value=body))


def claude_response(payload):
    return SimpleNamespace(stop_reason="end_turn", model="claude-opus-5-5",
                           content=[SimpleNamespace(type="text", text=json.dumps(payload))],
                           usage=SimpleNamespace(input_tokens=10, cache_read_input_tokens=0, cache_creation_input_tokens=0, output_tokens=5))


def stored_image(settings, tmp_path, data=PNG, mime="image/png", user_id=1):
    settings.MEDIA_ROOT = str(tmp_path)
    return store_attachment(user_id=user_id, data=data, mime_type=mime)


def test_attachment_images_are_bounded_and_size_checked(settings, tmp_path):
    settings.ATTACHMENT_MAX_BYTES = len(PNG)
    images = []
    for _ in range(4):
        images.append({"mime_type": "image/png", "local_path": stored_image(settings, tmp_path)["local_path"]})
    big = b"\x89PNG\r\n\x1a\n" + b"y" * 100
    images.append({"mime_type": "image/png", "local_path": stored_image(settings, tmp_path, big)["local_path"]})
    result = attachment_images(bundle(images))
    assert len(result) == 3
    assert all(mime == "image/png" and data.startswith("iVBOR") for mime, data in result)


def test_deepseek_sends_image_url_blocks(settings, tmp_path):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-key"
    settings.AI_DEEPSEEK_MODEL = "deepseek-flash"
    att = {"mime_type": "image/png", "local_path": stored_image(settings, tmp_path)["local_path"], "filename": "photo.png"}
    with patch("apps.ai.providers.deepseek_text.requests.post", return_value=deepseek_reply({"tasks": []})) as post:
        DeepSeekTextExtractor().extract(bundle([att]))
    content = post.call_args.kwargs["json"]["messages"][1]["content"]
    assert isinstance(content, list)
    assert content[0]["type"] == "text" and content[0]["text"].startswith("Planning time zone:")
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"] == f"data:image/png;base64,{base64.b64encode(PNG).decode()}"


def test_openai_sends_image_url_blocks(settings, tmp_path):
    settings.AI_TEXT_PROVIDER = "openai"
    settings.OPENAI_API_KEY = "test-key"
    att = {"mime_type": "image/png", "local_path": stored_image(settings, tmp_path)["local_path"], "filename": "photo.png"}
    with patch("apps.ai.providers.openai_text.requests.post", return_value=openai_reply({"tasks": []})) as post:
        OpenAITextExtractor().extract(bundle([att]))
    content = post.call_args.kwargs["json"]["messages"][1]["content"]
    assert isinstance(content, list)
    assert content[1]["type"] == "image_url" and content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_anthropic_sends_base64_image_blocks(settings, tmp_path):
    settings.AI_TEXT_PROVIDER = "anthropic"
    settings.ANTHROPIC_API_KEY = "test-key"
    settings.AI_ANTHROPIC_MODEL = "claude-opus-5-5"
    att = {"mime_type": "image/png", "local_path": stored_image(settings, tmp_path)["local_path"], "filename": "photo.png"}
    with patch("apps.ai.providers.anthropic_text.anthropic.Anthropic") as client:
        client.return_value.beta.messages.create.return_value = claude_response({"tasks": []})
        ClaudeTextExtractor().extract(bundle([att]))
    content = client.return_value.beta.messages.create.call_args.kwargs["messages"][0]["content"]
    assert isinstance(content, list)
    assert content[0]["type"] == "text"
    assert content[1] == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(PNG).decode()}}


def test_evidence_grounding_accepts_pdf_text_and_records_reads(settings, tmp_path):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-key"
    settings.AI_DEEPSEEK_MODEL = "deepseek-flash"
    settings.MEDIA_ROOT = str(tmp_path)
    pdf = minimal_pdf("Send the report by Friday")
    stored = store_attachment(user_id=1, data=pdf, mime_type="application/pdf")
    att = {"mime_type": "application/pdf", "local_path": stored["local_path"], "filename": "report.pdf"}
    payload = {"tasks": [{"title": "Send the report", "description": "", "evidence": "Send the report by Friday",
                          "kind": "deadline", "due_at": None, "due_date": None, "starts_at": None, "ends_at": None,
                          "source_timezone": "", "time_review": [], "assignee": "", "importance": "", "confidence": 0.9}]}
    with patch("apps.ai.providers.deepseek_text.requests.post", return_value=deepseek_reply(payload)) as post:
        result, route, provider, model = ModelRouter().extract(bundle([att], text="See attached."))
    assert route == "text" and provider == "deepseek"
    assert result.tasks[0].title == "Send the report"
    assert "Read 1 PDF (1 page)" in result.reasoning_summary
    assert result.read_attachments == {"pdfs": 1, "pages": 1, "images": 0}
    # The PDF text is inside the fence sent to the model.
    user_text = post.call_args.kwargs["json"]["messages"][1]["content"]
    assert "[Attachment: report.pdf (PDF, page 1-1)]" in user_text
    assert "Send the report by Friday" in user_text


def test_llm_engine_keeps_images_out_of_the_ocr_route(settings, tmp_path):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-key"
    settings.AI_DEEPSEEK_MODEL = "deepseek-flash"
    att = {"mime_type": "image/png", "local_path": stored_image(settings, tmp_path)["local_path"], "filename": "photo.png"}
    with patch("apps.ai.providers.deepseek_text.requests.post", return_value=deepseek_reply({"tasks": []})):
        result, route, provider, model = ModelRouter().extract(bundle([att]))
    assert route == "text" and provider == "deepseek"
