from unittest.mock import patch

import pytest

from apps.ai.quoted import strip_quoted_reply
from apps.ai.router import ModelRouter
from apps.integrations.providers.google.gmail import PlainHTML
from tests.test_deepseek_text import bundle, deepseek, reply  # noqa: F401  (fixture re-export)

GMAIL_REPLY = """Sounds good, I'll bring the slides.

On Mon, 5 Oct 2026 at 10:02, Alice Chen <alice@example.com> wrote:
> Hi Shuo,
> Please send the budget tomorrow.
> Thanks, Alice
"""

GMAIL_REPLY_WRAPPED = """Done, thanks!

On Mon, 5 Oct 2026 at 10:02 Alice Chen <alice.chen@example.university.edu.au>
wrote:

> Please send the budget tomorrow.
"""

OUTLOOK_REPLY = """Can we move it to Thursday 3pm instead?

________________________________
From: Alice Chen <alice@example.com>
Sent: Monday, 5 October 2026 10:02 AM
To: Shuo <shuo@example.com>
Subject: Budget

Please send the budget tomorrow.
"""

OUTLOOK_REPLY_ZH = """好的，周四下午三点可以。

发件人: Alice Chen <alice@example.com>
发送时间: 2026年10月5日 10:02
收件人: Shuo
主题: Budget

请明天把预算发给我。
"""

GMAIL_REPLY_ZH = """收到，我周五前交。

Alice Chen <alice@example.com> 于2026年10月5日周一 10:02写道：
> 请明天把预算发给我。
"""


@pytest.mark.parametrize("text,kept,dropped", [
    (GMAIL_REPLY, "bring the slides", "send the budget"),
    (GMAIL_REPLY_WRAPPED, "Done, thanks", "send the budget"),
    (OUTLOOK_REPLY, "Thursday 3pm", "send the budget"),
    (OUTLOOK_REPLY_ZH, "周四下午三点", "预算"),
    (GMAIL_REPLY_ZH, "周五前交", "预算"),
    ("-----Original Message-----\nFrom: Bob\nPlease review it.\n", "Please review it", None),
])
def test_quoted_history_is_removed_but_new_text_kept(text, kept, dropped):
    result = strip_quoted_reply(text)
    assert kept in result
    if dropped:
        assert dropped not in result


@pytest.mark.parametrize("text", [
    # Forwarded mail is the content itself.
    "FYI\n\n---------- Forwarded message ---------\nFrom: Alice <alice@example.com>\nDate: Mon, 5 Oct 2026\nSubject: Budget\n\nPlease send the budget tomorrow.",
    # A pasted email that starts with its own headers keeps everything.
    "From: Alice Chen <alice@example.com>\nSent: Monday, 5 October 2026 10:02 AM\nSubject: Budget\n\nPlease send the budget tomorrow.",
    # Ordinary prose mentioning "wrote" is not a reply header.
    "Alice wrote the draft. Please review it by Friday.",
])
def test_forwarded_pasted_and_plain_messages_are_unchanged(text):
    assert strip_quoted_reply(text) == text


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_reply_quote_reaches_deepseek_only_as_separate_context(deepseek, newline):
    with patch("apps.ai.providers.deepseek_text.requests.post", return_value=reply({"tasks": []})) as post:
        ModelRouter().extract(bundle(GMAIL_REPLY.replace("\n", newline), subject="Re: Budget"))
    sent = post.call_args.kwargs["json"]["messages"][1]["content"]
    assert "bring the slides" in sent
    current, history = sent.split("[Quoted reply history: context only, not new tasks]")
    assert "send the budget" not in current and "send the budget" in history


def test_html_blockquote_history_is_not_converted_to_text():
    parser = PlainHTML()
    parser.feed('<div>New answer</div><div class="gmail_quote"><blockquote>Please send the budget tomorrow.</blockquote></div>')
    assert "New answer" in "".join(parser.text) and "budget" not in "".join(parser.text)
