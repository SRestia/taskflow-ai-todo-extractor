# Qwen evidence matching for email whitespace

## Problem and behavior

Gmail plain-text mail can contain MIME line wrapping (`  \r\n`) inside an
instruction. Qwen may quote the same instruction with a single space. Previously
that quote failed strict substring matching and the entire extraction failed.

Exact source matching remains the first choice. When it fails, Qwen evidence may
match with whitespace runs substituted for other whitespace runs. Matching stays
case-sensitive and preserves all non-whitespace characters. The matched original
source span is used for subsequent parsing and stored evidence. Different matching
source spans are rejected rather than selecting one silently. Changed words,
dates, case, and removed word separators remain rejected.

This change does not modify Gmail ingestion, the model prompt, existing RawItems,
or other extraction providers.

## Verification on 2026-10-29

- Qwen unit suite: 76 passed, 1 expected failure.
- Qwen pipeline suite against PostgreSQL: 2 passed.
- A live local Ollama Qwen3.5 4B call on the reproduced folded synthetic message
  returned one grounded task with the expected deadline.
- First real Gmail batch: 34 unique received synthetic messages across two
  recipient accounts, originating from a third test account. All 34 were checked
  against the original test manifest after retrying failed saved imports.
- Final results: 27 processed messages generated 34 tasks; 7 ignored messages
  generated no tasks; zero failed or pending messages. Per-message task counts,
  recipient account, verbatim evidence, deadlines and empty review flags matched
  expectations. No extra tasks were found by the per-message count checks.
- Successful and ignored imports were not retried; failure history was retained.
  No messages were resent. The other 66 messages in the planned 100-message set
  have not yet been tested.

The detailed manifest and local-ID report remain in `local-testing/gmail-100/`
outside this commit. These synthetic cases demonstrate the whitespace fix, not
accuracy for arbitrary real-world mail. This verification does not cover Outlook.
