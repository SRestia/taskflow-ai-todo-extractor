"""Explicit source importance, separate from computed deadline urgency."""
import re

# Stored importance pins priority permanently, so only explicit wording counts.
# "whenever" and a bare "critical" are too often incidental ("critical path").
LOW = re.compile(
    r"\blow\s+priority\b"
    r"|\b(?:not\s+important|unimportant|no\s+rush|non[- ]?(?:urgent|critical))\b"
    r"|\b(?:not|isn['’]t|is\s+not|no\s+longer|nothing)\s+(?:(?:very|that|so|too|really|particularly|especially)\s+)?(?:urgent(?:ly)?|critical)\b"
    r"|不重要|(?:并)?不(?:太|是很|是特别|那么|很|是)?紧急|非紧急|低优先级",
    re.IGNORECASE,
)
URGENT = re.compile(r"\b(?:urgent(?:ly)?|asap|critical\s+priority|priority\s*:\s*critical)\b|紧急|最高优先级", re.IGNORECASE)


def explicit_importance(text, priority_labels=()):
    # Negated urgency must not match the positive urgent signal. Separate
    # positive urgent evidence wins when both low and urgent occur explicitly.
    if URGENT.search(LOW.sub("", text)):
        return "urgent"
    if LOW.search(text) or any(label.strip().lower() == "low" for label in priority_labels):
        return "low"
    return ""


def priority_from_text(text, *, allow_bare_labels=False):
    """Candidate priority shared by local extractors; bare labels are model priority spans."""
    importance = explicit_importance(text, [text] if allow_bare_labels else [])
    if importance:
        return "urgent" if importance == "urgent" else "normal"
    lowered = text.lower()
    if "important" in lowered or "high priority" in lowered or (allow_bare_labels and lowered.strip() == "high"):
        return "high"
    return "normal"
