"""Important-sender matching: one pattern query per request, then in-memory checks."""
from apps.accounts.models import ImportantSender
from apps.work.services.duplicates import owned_evidence


def important_sender_patterns(user_id: int) -> list[tuple[str, str]]:
    """[(pattern, label), ...] for the user, oldest first. One query per request."""
    return [(row.pattern, row.label or "") for row in ImportantSender.objects.filter(user_id=user_id).order_by("id")]


def task_sender_values(task) -> list[str]:
    """Sender names and emails from the task's evidence, without extra queries."""
    values: list[str] = []
    for evidence in owned_evidence(task):
        author = evidence.raw_item.author if isinstance(evidence.raw_item.author, dict) else {}
        for key in ("name", "email"):
            value = str(author.get(key) or "").strip()
            if value:
                values.append(value)
    return values


def match_important_sender(senders: list[str], patterns: list[tuple[str, str]]) -> dict | None:
    """The first pattern that is a case-insensitive substring of a sender value."""
    for pattern, label in patterns:
        needle = pattern.casefold()
        if any(needle in sender.casefold() for sender in senders):
            return {"label": label, "pattern": pattern}
    return None
