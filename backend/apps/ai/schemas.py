from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class ContentBundle:
    subject: str
    text: str
    attachments: list[dict[str, Any]]
    source_label: str
    planning_timezone: str = "Australia/Sydney"
    event_type: str = ""
    structured_payload: dict[str, Any] = field(default_factory=dict)
    reference_at: datetime | None = None
    # Text another engine read from the image attachments; it is also appended to `text`.
    image_text: str = ""
    # Reply history is context for current tasks, never a source of new tasks.
    quoted_context: str = ""


@dataclass(frozen=True)
class TaskCandidate:
    title: str
    description: str
    assignee: str
    due_at: datetime | None
    starts_at: datetime | None
    ends_at: datetime | None
    priority: str
    confidence: float
    evidence_excerpt: str
    due_date: date | None = None
    review_reasons: tuple[str, ...] = ()
    time_interpretation: dict[str, Any] | None = None
    ai_importance: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["due_at"] = self.due_at.isoformat() if self.due_at else None
        payload["due_date"] = self.due_date.isoformat() if self.due_date else None
        payload["starts_at"] = self.starts_at.isoformat() if self.starts_at else None
        payload["ends_at"] = self.ends_at.isoformat() if self.ends_at else None
        return payload


@dataclass(frozen=True)
class ExtractionResult:
    is_actionable: bool
    tasks: list[TaskCandidate]
    reasoning_summary: str
    usage: dict[str, int] = field(default_factory=dict)
    read_attachments: dict[str, int] = field(default_factory=dict)
    # The separate image engine's call: {"provider", "model", "usage"}.
    image_read: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "is_actionable": self.is_actionable,
            "tasks": [task.to_dict() for task in self.tasks],
            "reasoning_summary": self.reasoning_summary,
        }
        if self.usage:
            payload["usage"] = self.usage
        if self.read_attachments:
            payload["read_attachments"] = self.read_attachments
        if self.image_read:
            payload["image_read"] = self.image_read
        return payload
