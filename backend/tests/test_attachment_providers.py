import base64
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from apps.inbox.models import Attachment
from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.ingest import ingest_event
from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.google.gmail import GmailClient
from apps.integrations.providers.microsoft.outlook import OutlookClient
from apps.integrations.sync import load_gmail_attachments


def gmail_envelope(connection_id, attachments):
    return EventEnvelope(
        event_id="gmail:message:m1", provider="gmail", connection_id=connection_id,
        event_type="email", external_id="m1", conversation_id="",
        occurred_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
        author={"name": "Sender", "email": "sender@example.test"}, recipients=[],
        subject="Attachment", text="See attached", attachments=attachments,
    )


def test_gmail_attachment_bytes_decode_and_normalize_collects(monkeypatch):
    client = GmailClient()
    raw = {"data": base64.urlsafe_b64encode(b"%PDF-1.4").decode().rstrip("=")}
    monkeypatch.setattr(client, "get", lambda path, token, **params: raw)
    assert client.attachment_bytes("m1", "att1", "token") == b"%PDF-1.4"

    message = {"id": "m1", "threadId": "t1", "internalDate": "1790989200000", "labelIds": ["INBOX"], "payload": {
        "mimeType": "text/plain", "headers": [{"name": "From", "value": "S <s@example.test>"}, {"name": "Subject", "value": "Pdf"}],
        "body": {"data": base64.urlsafe_b64encode(b"See attached").decode().rstrip("=")},
        "parts": [{"filename": "report.pdf", "mimeType": "application/pdf", "body": {"attachmentId": "a1", "size": 8}}],
    }}
    envelope = client.normalize(message, 1)
    assert envelope.attachments[0]["filename"] == "report.pdf"
    assert envelope.attachments[0]["external_id"] == "a1"


def test_gmail_fetch_stores_and_ingests_attachment(settings, tmp_path, demo_user, demo_connections):
    settings.MEDIA_ROOT = str(tmp_path)
    connection = next(item for item in demo_connections if item.provider == "gmail")
    pdf = b"%PDF-1.4 fake pdf body"
    client = GmailClient()
    envelope = gmail_envelope(connection.id, [
        {"external_id": "att1", "filename": "report.pdf", "mime_type": "application/pdf", "size_bytes": len(pdf), "metadata": {}},
    ])
    fetched = []

    def fetch(path):
        fetched.append(path)
        return {"data": base64.urlsafe_b64encode(pdf).decode().rstrip("=")}

    enriched = load_gmail_attachments(client, fetch, envelope, user_id=demo_user.id)
    assert fetched == ["messages/m1/attachments/att1"]
    item = enriched.attachments[0]
    assert item["checksum"] == hashlib.sha256(pdf).hexdigest()
    assert Path(item["local_path"]).read_bytes() == pdf
    raw_item, _ = ingest_event(enriched, user_id=demo_user.id, enqueue=False)
    attachment = Attachment.objects.get(raw_item=raw_item)
    assert attachment.local_path == item["local_path"] and attachment.mime_type == "application/pdf"


def test_gmail_drops_wrong_magic_and_missing_attachments(settings, tmp_path, demo_user):
    settings.MEDIA_ROOT = str(tmp_path)
    client = GmailClient()

    def bad_fetch(path):
        return {"data": base64.urlsafe_b64encode(b"not a pdf").decode().rstrip("=")}

    envelope = gmail_envelope(1, [{"external_id": "att1", "filename": "fake.pdf", "mime_type": "application/pdf", "size_bytes": 10, "metadata": {}}])
    enriched = load_gmail_attachments(client, bad_fetch, envelope, user_id=demo_user.id)
    assert enriched.attachments[0]["metadata"]["skipped_reason"] == "invalid_content"
    assert not enriched.attachments[0].get("local_path")

    def missing_fetch(path):
        raise ProviderError("missing")

    enriched = load_gmail_attachments(client, missing_fetch, envelope, user_id=demo_user.id)
    assert enriched.attachments[0]["metadata"]["skipped_reason"] == "missing"

    def transient_fetch(path):
        raise ProviderError("temporary")

    with pytest.raises(ProviderError):
        load_gmail_attachments(client, transient_fetch, envelope, user_id=demo_user.id)


def test_outlook_fetch_page_reads_file_attachments(settings, tmp_path, demo_user):
    settings.MEDIA_ROOT = str(tmp_path)
    pdf = b"%PDF-1.4 fake pdf body"
    message = {
        "id": "AQMk-message", "receivedDateTime": "2026-10-06T09:00:00Z", "subject": "Report",
        "hasAttachments": True, "body": {"contentType": "text", "content": "See attached"},
        "from": {"emailAddress": {"name": "Sender", "address": "sender@example.test"}},
        "toRecipients": [], "conversationId": "conv", "webLink": "https://outlook.example/message",
    }
    listing = {"value": [{"@odata.type": "#microsoft.graph.fileAttachment", "id": "AAMk-att", "name": "report.pdf",
                          "contentType": "application/pdf", "size": len(pdf), "contentBytes": base64.b64encode(pdf).decode()}]}
    client = OutlookClient()
    with patch.object(OutlookClient, "get") as get:
        get.side_effect = [{"value": [message]}, listing]
        envelopes, state, more = client.fetch_page(
            "token", {"mailbox_scope": "inbox-v1", "since": "2026-10-01T00:00:00+00:00", "until": "2026-10-08T00:00:00+00:00"},
            1, user_id=demo_user.id,
        )
    assert more is False and len(envelopes) == 1
    att = envelopes[0].attachments[0]
    assert att["mime_type"] == "application/pdf" and att["filename"] == "report.pdf"
    assert att["checksum"] == hashlib.sha256(pdf).hexdigest()
    assert Path(att["local_path"]).read_bytes() == pdf
    assert get.call_args_list[0].args[0] == "me/mailFolders/inbox/messages"
    assert "hasAttachments" in get.call_args_list[0].kwargs["$select"]
    assert get.call_args_list[1].args[0] == "me/messages/AQMk-message/attachments"


def test_outlook_attachments_path_is_narrowly_allowed():
    client = OutlookClient()
    with patch("apps.integrations.providers.microsoft.outlook.request_json", return_value={"value": []}) as request:
        assert client.get("me/messages/AQMk-valid-123/attachments", "token") == {"value": []}
        request.assert_called_once()
    for path in ("me/messages", "me/messages/../mailFolders/inbox/messages", "me/messages/x/attachments/value", "users/other/messages/x/attachments"):
        with patch("apps.integrations.providers.microsoft.outlook.request_json") as request:
            with pytest.raises(ProviderError):
                client.get(path, "token")
        request.assert_not_called()
