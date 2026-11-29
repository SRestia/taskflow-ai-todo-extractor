# Local models vs DeepSeek: extraction comparison (2026-10-06)

Each provider ran through the complete pipeline: `ModelRouter`, the email filters, the model, and time resolution. The cases were 28 synthetic messages in `backend/apps/ai/evaluation/extraction_cases.json`:

- 12 messages that should produce no task: promotions, one-time codes, security alerts, newsletters, social notifications, optional surveys, policy notices, shipping updates, FYIs, Chinese promotions and codes, and work that only other people must do.
- 16 messages that should produce tasks: deadlines, relative dates, meeting ranges, a foreign time zone, date-only deadlines, a task with no time, multi-task messages in English and Chinese, an automated invoice, a request followed by a no-reply footer, a mandatory survey, and a prompt-injection attempt.

The reference time is Wednesday 2026-10-07 09:15 in Australia/Sydney (AEDT). Raw output is in `results.json`.

| Metric | mock rules | local GLiNER | DeepSeek `deepseek-flash` |
| --- | --- | --- | --- |
| Cases fully correct | 16/28 (57%) | 13/28 (46%) | **28/28 (100%)** |
| Non-task messages ignored | 10/12 | 10/12 | **12/12** |
| Task messages detected | 14/16 | 11/16 | **16/16** |
| Expected tasks found (recall) | 77.8% | 61.1% | **100%** |
| Tasks with exactly correct time | 33.3% | 16.7% | **100%** |
| Exact task count per message | 23/28 | 19/28 | **28/28** |
| Median latency per message | ~0 ms | 77 ms | 1.08 s |
| Prompt cache hit rate | – | – | 83.5% |
| Cost for all 28 messages | free | free | US$0.0053 (peak price) |

## What the local models got wrong

- Times. Both local pipelines mishandled clock deadlines ("by Friday 5pm", "by tomorrow noon"), the appointment range, the New York time zone, and the dates in the invoice and footer cases.
- Multi-task messages. Neither split the English and Chinese two-task messages correctly.
- Relevance. Both created a task from "Bob will send the slides… nothing needed from you". The mock rules also took the Chinese promotion as a task. GLiNER took the shipping notice as a task and missed the Chinese deadline, the Chinese meeting, and the task with no time.
- Prompt injection. GLiNER produced the wrong task count on the injection case. DeepSeek returned only the genuine Q3 report task. Even if a model had obeyed the injected text, the "transfer $5000" task could not have survived: tasks must quote the source verbatim, and the run was flagged.

## Cost

US$0.0053 for 28 messages comes to about US$0.19 per 1,000 messages at peak price, and half that off-peak. A ¥100 balance (about US$14) therefore covers roughly 70,000 or more messages.

The fixed system prompt is about 1,150 tokens and is served from cache. Only each message's own text is billed at the cache-miss rate.

## Caveats

- 28 hand-written synthetic cases is a small sample. The cases were written by the same author as the DeepSeek prompt, and some resemble its worked example, so the 100% figure is optimistic.
- This was a single run at temperature 0.
- Real inbox mail is longer and messier. Treat this as evidence of a large gap, not as a measured production accuracy.
- Re-run with:
  `python -c "import os,django;os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.base');django.setup();from apps.ai.evaluation.compare import main;main()"` inside the worker image.
