from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_naive, make_aware

from apps.integrations.models import Provider


@dataclass(frozen=True)
class EventEnvelope:
    event_id: str
    provider: str
    connection_id: int
    event_type: str
    external_id: str
    conversation_id: str
    occurred_at: datetime
    author: dict[str, Any]
    recipients: list[dict[str, Any]]
    subject: str
    text: str
    attachments: list[dict[str, Any]] = field(default_factory=list)
    permalink: str = ""
    raw_payload: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EventEnvelope":
        required = [
            "event_id",
            "provider",
            "connection_id",
            "event_type",
            "external_id",
            "occurred_at",
            "author",
            "recipients",
            "subject",
            "text",
        ]
        missing = [key for key in required if data.get(key) in (None, "")]
        if missing:
            raise ValueError(f"Missing EventEnvelope fields: {', '.join(missing)}")
        if data["provider"] not in Provider.values:
            raise ValueError(f"Unsupported provider: {data['provider']}")

        occurred_at = data["occurred_at"]
        if isinstance(occurred_at, str):
            parsed = parse_datetime(occurred_at)
            if parsed is None:
                raise ValueError("occurred_at must be an ISO datetime")
            occurred_at = parsed
        if is_naive(occurred_at):
            occurred_at = make_aware(occurred_at)

        recipients = data.get("recipients", [])
        attachments = data.get("attachments", [])
        if not isinstance(data.get("author"), dict):
            raise ValueError("author must be an object")
        if not isinstance(recipients, list):
            raise ValueError("recipients must be a list")
        if not isinstance(attachments, list):
            raise ValueError("attachments must be a list")

        return cls(
            event_id=str(data["event_id"]),
            provider=str(data["provider"]),
            connection_id=int(data["connection_id"]),
            event_type=str(data["event_type"]),
            external_id=str(data["external_id"]),
            conversation_id=str(data.get("conversation_id", "")),
            occurred_at=occurred_at,
            author=data["author"],
            recipients=recipients,
            subject=str(data.get("subject", "")),
            text=str(data.get("text", "")),
            attachments=attachments,
            permalink=str(data.get("permalink", "")),
            raw_payload=data.get("raw_payload", {}),
        )

    def to_content_hash_payload(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "external_id": self.external_id,
            "subject": self.subject,
            "text": self.text,
            "attachments": [
                {
                    "external_id": item.get("external_id", ""),
                    "filename": item.get("filename", ""),
                    "checksum": item.get("checksum", ""),
                }
                for item in self.attachments
            ],
        }
