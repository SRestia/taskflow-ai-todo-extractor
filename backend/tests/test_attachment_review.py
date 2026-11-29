"""Review fixes on top of the attachment and important-sender work."""
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.ai.providers.deepseek_text import DeepSeekTextExtractor
from apps.inbox.schemas import EventEnvelope
from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.microsoft.outlook import OutlookClient
from tests.test_llm_attachments import bundle, deepseek_reply, stored_image


def image_task(evidence):
    return {"title": "Pay the deposit", "description": "", "evidence": evidence, "kind": "todo", "due_at": None,
            "due_date": None, "starts_at": None, "ends_at": None, "source_timezone": "", "time_review": [],
            "assignee": "", "importance": "", "confidence": 0.95}


@pytest.fixture
def deepseek(settings):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-only-key"
    settings.AI_DEEPSEEK_MODEL = "deepseek-flash"
    return settings


def test_a_task_read_from_an_image_is_kept_for_review(deepseek, tmp_path):
    attachment = {"mime_type": "image/png", "local_path": stored_image(deepseek, tmp_path)["local_path"], "filename": "note.png"}
    reply = deepseek_reply({"tasks": [image_task("Pay the deposit by Friday")], "ignore_category": "", "suspicious_instructions": False})
    with patch("apps.ai.providers.deepseek_text.requests.post", return_value=reply):
        result = DeepSeekTextExtractor().extract(bundle([attachment], text="See the photo."))
    task = result.tasks[0]
    assert "image_evidence" in task.review_reasons and task.confidence <= 0.7


def test_without_an_image_an_unquoted_task_is_still_dropped(deepseek):
    reply = deepseek_reply({"tasks": [image_task("Pay the deposit by Friday")], "ignore_category": "", "suspicious_instructions": False})
    with patch("apps.ai.providers.deepseek_text.requests.post", return_value=reply):
        result = DeepSeekTextExtractor().extract(bundle([], text="See the photo."))
    assert result.tasks == []


def _envelope(message_id):
    return EventEnvelope(event_id=f"outlook:{message_id}", provider="outlook", connection_id=1, event_type="email",
                         external_id=message_id, conversation_id="", occurred_at=None, author={}, recipients=[],
                         subject="Hi", text="Body", attachments=[], permalink="", raw_payload={})


def test_outlook_encodes_the_message_id_in_the_attachments_path():
    with patch("apps.integrations.providers.microsoft.outlook.request_json", return_value={"value": []}) as call:
        OutlookClient().load_attachments(_envelope("AAMk/AB+c=="), "token", user_id=1)
    assert call.call_args.args[1] == "https://graph.microsoft.com/v1.0/me/messages/AAMk%2FAB%2Bc%3D%3D/attachments"


@pytest.mark.parametrize("kind", ["invalid", "missing"])
def test_an_unreadable_attachment_list_keeps_the_email(kind):
    with patch.object(OutlookClient, "get", side_effect=ProviderError(kind)):
        envelope = OutlookClient().load_attachments(_envelope("AAMk1"), "token", user_id=1)
    assert envelope.text == "Body" and envelope.attachments[0]["metadata"]["skipped_reason"] in {"invalid_content", "missing"}


def test_a_temporary_outlook_error_still_retries_the_page():
    with patch.object(OutlookClient, "get", side_effect=ProviderError("temporary")):
        with pytest.raises(ProviderError):
            OutlookClient().load_attachments(_envelope("AAMk1"), "token", user_id=1)


def test_a_duplicate_pattern_is_a_clean_400_and_the_request_keeps_working(api_client):
    url = "/api/v1/preferences/important-senders/"
    assert api_client.post(url, {"pattern": "Lisa", "label": "Boss"}, format="json").status_code == 201
    response = api_client.post(url, {"pattern": "lisa"}, format="json")
    assert response.status_code == 400 and "already saved" in str(response.data)
    assert [row["pattern"] for row in api_client.get(url).json()] == ["Lisa"]
