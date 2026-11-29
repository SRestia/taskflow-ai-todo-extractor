import pytest
from django.utils import timezone

from apps.inbox.schemas import EventEnvelope


def test_event_envelope_validates_required_fields():
    envelope = EventEnvelope.from_dict(
        {
            "event_id": "evt-1",
            "provider": "gmail",
            "connection_id": 1,
            "event_type": "message",
            "external_id": "msg-1",
            "occurred_at": timezone.now().isoformat(),
            "author": {"email": "sender@example.local"},
            "recipients": [],
            "subject": "Prepare update",
            "text": "Please send this by 2026-09-01T10:00:00+00:00",
        }
    )
    assert envelope.provider == "gmail"
    assert envelope.occurred_at.tzinfo is not None


def test_event_envelope_rejects_unknown_provider():
    with pytest.raises(ValueError):
        EventEnvelope.from_dict(
            {
                "event_id": "evt-1",
                "provider": "unknown",
                "connection_id": 1,
                "event_type": "message",
                "external_id": "msg-1",
                "occurred_at": timezone.now().isoformat(),
                "author": {},
                "recipients": [],
                "subject": "",
                "text": "hello",
            }
        )
