# Qwen backend reliability - issue #29

Verified locally on 13 October 2026 against the main baseline `1aa2209`.
This work preserves the EventEnvelope -> RawItem -> ContentBundle ->
ExtractionResult -> Task/Evidence/TimeBlock pipeline and existing ownership,
transaction and duplicate-resolution rules. It needs no database migration.

## Source evidence and time assignment

Qwen must return a nonempty title and a **verbatim evidence** string for every
task. The prompt places the communication inside a random data delimiter and
asks for the complete instruction, including its time and timezone, in the
source language. This reduces instruction confusion; it is not a guarantee
against prompt injection or a general accuracy claim.

Every result is validated before task writes. Ungrounded evidence, missing or
invalid fields, malformed JSON and truncated output fail the extraction rather
than marking it as a successful empty import. A genuine `{"tasks": []}` remains
non-actionable. Markdown-fenced valid JSON is still accepted.

Time comes from the quoted instruction and the shared deterministic parser,
not a translated/generated deadline. A unique matching source instruction can
restore a time omitted from the quote. If multiple tasks share the same source
instruction or a quote matches different instructions, the times are cleared
and `shared_time_uncertain` requires review. Dates are never distributed to all
tasks based on the whole message. Importance is also scoped per instruction
when a message contains multiple tasks.

Complete meetings now supply `starts_at`/`ends_at`, allowing the existing work
service to persist TimeBlock records and calculate rest conflicts. Date-only
and timed deadlines still occupy no calendar interval. Incomplete or ambiguous
meetings include a meeting-specific review reason recognized by the current
frontend queue; DST ambiguity retains the underlying reason as well.

Evidence excerpts and descriptions use source text instead of generated task
titles. Historical tasks are not automatically rewritten or reprocessed.

## Failures and availability

- `QwenUnavailableError` identifies transport failures, HTTP 408/429 and server
  errors. These enter the existing bounded retry schedule: 2 minutes, 10
  minutes, 30 minutes, 1 hour, 3 hours and 6 hours; subsequent attempts require
  explicit retry.
- Other request/configuration errors and `QwenOutputError` preserve the source
  and record an extraction failure, without an endless automatic retry loop.
- Failure messages do not expose response bodies, source content, credentials
  or connection details. Invalid Qwen configuration cannot prevent the failed
  attempt from being recorded.
- Authenticated `/api/v1/ai/status/` probes Ollama's model list with a two-second
  timeout. Ready requires both a responding service and the configured model
  in that list. This does not prove inference capacity or output accuracy.
- Native MLX checks installed dependencies and cached model assets without
  downloading or loading a second model in the API process. These checks are
  covered by isolated tests; native MLX inference was not live-tested here.
- Failure persistence reads provider metadata without a network probe. Other
  providers retain their existing status behavior.

## Validation

The final Docker build used the unchanged base requirements and a local
Apple Silicon CPU-only PyTorch override, which is not committed to the branch.
PostgreSQL was used for backend tests; no SQLite fallback was used.

| Check | Result |
| --- | --- |
| Full backend suite | 693 passed |
| Frontend suite | 125 passed |
| Django check, migration drift, applied migrations | Passed; no schema changes |
| Frontend lint, typecheck, production build | Passed; existing bundle-size warning remains |
| Git whitespace check | Passed |

The backend suite adds 48 cases over the 645-test baseline. Regressions cover
invalid output, error classification, source grounding, Chinese per-item
deadlines, shared/ambiguous instructions, DST ambiguity, deadline/calendar
distinctions, provider health, authenticated pipeline persistence, replay,
distinct events, duplicate candidates and recovery without partial writes.

Live local Ollama `qwen3.5:4b` checks also passed through the authenticated
import API and a real Celery worker:

| Synthetic input | Verified result |
| --- | --- |
| Two Chinese instructions with separate explicit deadlines | `2026-10-16T06:00:00Z` and `2026-10-18T23:00:00Z`; each evidence excerpt occurs in its source |
| Same request ID submitted again | Same RawItem, same two tasks, no new extraction |
| 15 October 2026, 10am-11am Sydney meeting | One calendar TimeBlock, `2026-10-14T23:00:00Z` to `2026-10-15T00:00:00Z` |
| 17 October meeting at 10am with no end | `needs_review`, `missing_meeting_end`, no invented interval |
| Ollama stopped | Ready false; source failed with a future retry time, no partial tasks |
| Ollama restarted and explicit retry | Ready true; same RawItem, one task and two attempt records |

The live recovery check used explicit retry after observing the scheduled retry
intent; automatic recovery delivery is verified by the PostgreSQL regression
suite. Real mailbox/workspace acceptance, native MLX inference, long-duration
load, large-message output budgets and OCR intake are outside these checks.
The retained `0.8` confidence is an uncalibrated provider heuristic, not measured
80% accuracy. General model quality and semantic evidence correctness still
require a labelled evaluation set.

Reproduce automated checks from the repository root using the configured local
Compose stack:

```sh
docker compose run --rm --no-deps backend python -m pytest -q
docker compose run --rm --no-deps frontend sh -c 'npm run lint && npm run typecheck && npm test -- --run && npm run build'
```

These commands use the separate pytest database configured by
`config.settings.test`, rather than the application's development database.

Issue and implementation discussion took place in the team's private course repository (issue #29).
