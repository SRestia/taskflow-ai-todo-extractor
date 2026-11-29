import re

ACTION = re.compile(r"\b(?:please|todo|follow[- ]up|prepare|send|submit|update|review|meet|call|appointment|session)\b|\bmeeting\b(?!\s+(?:link|url))|会议|开会|请|截止|提交", re.IGNORECASE)
BOUNDARY = re.compile(r"\n+|[;；。!?！？]+|(?<=[a-zA-Z0-9])[.]\s+(?=[A-Z]|Also\b)")


def item_spans(text):
    spans, start = [], 0
    for match in BOUNDARY.finditer(text):
        if text[start:match.start()].strip():
            spans.append((start, match.start(), text[start:match.start()].strip()))
        start = match.end()
    if text[start:].strip():
        spans.append((start, len(text), text[start:].strip()))
    grouped = []
    for span in spans:
        if grouped and re.match(r"(?:This is\b|Priority\s*:|Meeting (?:link|url)\s*:|会议链接)", span[2], re.IGNORECASE):
            previous = grouped.pop()
            grouped.append((previous[0], span[1], text[previous[0]:span[1]].strip()))
        else:
            grouped.append(span)
    return grouped


def clean_item(text):
    return re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", text).strip()


def item_context(subject, fragment):
    return f"{subject}\n{fragment}" if subject.strip() and subject.strip() not in fragment else fragment
