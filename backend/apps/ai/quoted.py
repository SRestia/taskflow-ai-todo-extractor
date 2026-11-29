"""Drop quoted reply history so earlier requests are not extracted again from each reply.

Only the part above the first reply header is kept. Forwarded mail is content, not history, and a
message that starts with its own headers (a pasted email) is left whole.
"""
import re

GMAIL_ATTRIBUTION = re.compile(r"^On\b.*\d.*\bwrote:\s*$", re.I)
GMAIL_ATTRIBUTION_START = re.compile(r"^On\b.*\d", re.I)
GMAIL_ATTRIBUTION_ZH = re.compile(r"于.*\d.*写道[:：]\s*$")
ORIGINAL_MESSAGE = re.compile(r"^-{2,}\s*(?:Original Message|原始邮件)\s*-{2,}\s*$", re.I)
SEPARATOR = re.compile(r"^_{10,}\s*$")
HEADER_FROM = re.compile(r"^(?:From|发件人)\s*[:：]", re.I)
HEADER_SENT = re.compile(r"^(?:Sent|Date|发送时间|日期)\s*[:：]", re.I)
FORWARD_MARKER = re.compile(r"Forwarded message|Begin forwarded message|转发的邮件|轉寄的郵件", re.I)
FORWARD_SUBJECT = re.compile(r"^\s*(?:fwd?|转发|轉寄)\s*[:：]", re.I)


def _reply_header_at(lines: list[str], index: int) -> bool:
    line = lines[index].strip()
    following = [item.strip() for item in lines[index + 1:index + 5]]
    if GMAIL_ATTRIBUTION.match(line) or GMAIL_ATTRIBUTION_ZH.search(line) or ORIGINAL_MESSAGE.match(line):
        return True
    if GMAIL_ATTRIBUTION_START.match(line) and following and re.search(r"\bwrote:\s*$", following[0], re.I):
        return True  # Gmail wraps a long attribution line before "wrote:".
    if SEPARATOR.match(line):
        return any(HEADER_FROM.match(item) for item in following[:2])
    return bool(HEADER_FROM.match(line) and any(HEADER_SENT.match(item) for item in following))


def strip_quoted_reply(text: str, subject: str = "") -> str:
    if FORWARD_SUBJECT.match(subject):
        return text
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if FORWARD_MARKER.search(line):
            return text
        if not _reply_header_at(lines, index):
            continue
        kept = lines[:index]
        # A header at the very top means a pasted or forwarded email, not a reply on top of history.
        if not any(item.strip() and not item.lstrip().startswith(">") for item in kept):
            return text
        return "\n".join(kept).rstrip()
    return text
