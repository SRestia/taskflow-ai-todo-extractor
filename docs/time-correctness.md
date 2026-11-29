# Stage 4: Time Recognition and Calendar Correctness

Verified locally on 2026-10-04. This is not a production-readiness claim.

## Status and Evidence

| Area | Status | Evidence / limit |
| --- | --- | --- |
| Fixed time regression set | Implemented and verified | 32 synthetic cases, fixture version 1, recorded before changes |
| Deterministic time rules | Verified for the fixed set | 13/32 before, 32/32 after |
| Actual local GLiNER pipeline | Partial | 6/32 before, 17/32 after; missing tasks remain |
| Per-item time assignment | Implemented and tested | Separate bullets/sentences, no message-wide time fallback for another item |
| Precise deadline vs appointment | Implemented and tested | Deadlines create no TimeBlock and do not trigger appointment/rest overlap warnings |
| DST uncertainty | Implemented and tested | Unknown/duplicate local instants require confirmation; explicit numeric offsets identify an instant |
| Calendar conflict consistency | Implemented and verified | Month and Day List agree; completed/dismissed tasks do not count as active conflicts |
| Basic iCalendar reading | Implemented and verified | Manual .ics import, multiple VEVENT/VTODO entries, no model needed |
| Invitation updates/cancellations/recurrence | Not implemented | Review only; never modifies another existing event automatically |
| Hosted CI | Unverified | Local isolated CI checks passed; no online workflow was run in this stage |

The exact-case score requires the expected task count, every time field and the
review-reason set to match. It is NOT an accuracy estimate for arbitrary emails.
This is a small synthetic development/regression set used during implementation,
not an independent held-out benchmark. Task titles, assignee quality and calibrated
confidence are not scored. Chinese rules passing does not prove Chinese model recall.

The four JSON reports are in `docs/evaluations/time-2026-10-04/`.
The original before reports were preserved, not regenerated using the new code.
The after reports contain package versions, device, threshold and model identifier.
The fixed reference instant is `2026-09-21T00:00:00+10:00`.

## Time Semantics

- Exact deadlines use `Task.due_at`; pure dates use `Task.due_date`.
- Only a known start AND end create a TimeBlock. No automatic one-hour appointment
  is invented from a deadline or an incomplete meeting.
- Known source offsets, supported city names and IANA zones override the captured
  planning zone. Ambiguous labels such as US time or EST require review unless an
  explicit numeric offset already identifies the relevant instant.
- Unzoned text uses the planning zone captured at ingestion, not UTC by default.
- Relative dates use the source's `RawItem.occurred_at`, retained on retries.
  `today`, `tomorrow`, Chinese equivalents and end-of-this-month are supported.
  `next Wednesday` means Wednesday in the next ISO Monday-based calendar week.
  A bare weekday is ambiguous. An explicit civil date takes precedence over a
  bare weekday label; weekday/date contradictions are not currently validated.
- Supported clocks include AM/PM, 24-hour, some Chinese clocks and increasing
  compact ranges. Unsupported/contradictory arrangements are not a general NLP parser.
- Bullets and common sentence boundaries form item contexts; an untimed second
  item does not inherit the first item's time. Date-only NER entities can trigger
  the existing fallback task creation, now scoped to action items in the body.
- `time_interpretation` records source text, source/planning zones, interpretation
  basis, precision and a relative reference where applicable. Original source text
  and structured data remain in RawItem. Metadata is evidence, not proof of correctness.
- Known instants remain UTC-backed and are displayed in the selected user zone.
  Date-only items retain their original date. This stage does not reinterpret or
  rewrite legacy task timestamps.

## DST and Review Policy

For imported or manually entered local timestamps, `possible_instants` round-trips
both folds through UTC. Zero matches means a skipped clock time; two matches means
a repeated clock time. Neither silently becomes an appointment or exact deadline.
A numerical ISO offset is authoritative even if that wall time would be missing in
the user's planning zone. Manual API writes without an offset use the authenticated
user's planning zone and reject missing/repeated times with a validation error.

Rest rules remain weekday + wall-clock times + IANA zone. Each occurrence is
converted at conflict-check time. For rest boundaries in a repeated hour, the
earliest start and latest end protect both occurrences. A skipped boundary advances
to the first real minute after the gap. Overnight rules inspect the previous day.
Tests include both Sydney repeated-hour instants, the skipped hour and overnight
rest across the transition.

Created tasks with unresolved meeting dates, times, ends, zones or DST instants use
`needs_review` and specific English messages in Import, task details and Day List.
Explicitly saving a concrete date/deadline/window records `user_confirmed` time
metadata and clears temporal uncertainty; rest and duplicate reasons remain subject
to their own checks. Completed/dismissed appointments no longer display active
rest indicators.

The weekly grid still uses 24 wall-clock rows. It does NOT expose separate rows for
both occurrences of a repeated DST hour or remove the skipped hour. Offset-bearing
time labels and UTC conflict comparisons reduce ambiguity, but this special-day
visual layout is still a limitation.

## Basic iCalendar Import

Use Import -> Source file -> choose `.ics`. The Format selector switches to
`iCalendar (.ics)`. The original text is saved through EventEnvelope -> RawItem,
then the worker uses `icalendar==7.3.0` to parse it. No external link is fetched.
Plain text, `.txt`, `.md` and `.eml` remain a separate text-import route.
The existing image/PDF upload route is unchanged.

`POST /api/v1/import/text/` accepts optional `content_format: "text" | "icalendar"`.
It still requires session authentication and CSRF protection. Format participates
in retry/idempotency matching, so the same request ID cannot silently change format.
An AIRun records route `calendar`, provider `icalendar`, model `icalendar-7.3.0`.

- VEVENT: DTSTART + DTEND or DURATION; UTC, IANA TZID and floating local clocks.
- VTODO: exact or date-only DUE, with no appointment block.
- Date-only VEVENT: date task; exclusive end recorded. Multiple-day all-day events
  require review and are not expanded across the calendar.
- UID, SEQUENCE, RECURRENCE-ID, METHOD and STATUS are recorded as evidence.
- RRULE/RDATE/EXDATE/RECURRENCE-ID, cancellation or SEQUENCE > 0 require review.
  They create no scheduled block and never overwrite/cancel the original task.
- Custom VTIMEZONE names not resolvable as IANA identifiers require review.
- Malformed calendars persist a failed processing record using Stage 3 recovery.
- The reader accepts 1-100 event/task components. It is not a complete calendar
  synchronization engine or a parser for every possible provider extension.

The migration `ai/0002_calendar_route.py` changes AIRun route choices only.
A local PostgreSQL custom-format backup was made before applying the migration;
its archive table of contents was readable. A full restore was not exercised.
The backup is outside Git and contains local development data; do not publish it.

The synthetic sample `docs/examples/time-correctness.ics` contains two overlapping
meetings, two deadlines at the same time, an incomplete meeting and a date-only task.

## Verification

Local isolated PostgreSQL CI: **228 backend tests and 35 frontend tests passed**.
Dependency consistency, Django checks, migration checks, frontend lint, types and
production build passed. The existing large-JavaScript-chunk warning remains.
Rule and patched-NER tests are distinct from actual-model evaluation.

Run rule and actual-model evaluations without writing business data:

```sh
docker compose exec backend python manage.py evaluate_times --provider rules --output /tmp/rules.json
docker compose exec backend python manage.py evaluate_times --provider gliner --output /tmp/gliner.json
```

The actual model run used CPU, threshold 0.4, `urchade/gliner_small-v2.1`, GLiNER
0.2.28, Torch 2.14.1, Transformers 5.13.1, huggingface-hub 1.33.0 and tzdata 2026.3.
It is local inference, not a cloud LLM. Model loading may contact Hugging Face for
weights/configuration. Model revision and transitive dependencies are not all pinned.

Browser smoke checks used an isolated temporary user:

- Selected the sample file; observed queued/completed processing and six tasks.
- Checked UTC storage against Sydney GMT+11 display and pure-date preservation.
- Month/Day List marked overlapping meetings, not the two identical deadlines.
- Completing one meeting removed both conflict indicators after cache refresh.
- Opened the incomplete meeting editor, saved 15:00-16:00; review cleared and the
  schedule appeared. Import results refreshed to the user-confirmed time.
- Actual GLiNER worker import with a separate subject retained the body's exact deadline.
- Checked desktop 1280x900 and mobile 390x844; mobile Import had no page overflow;
  no browser console errors were observed.
- Verified future appointments did not appear as floating tasks on creation day.

Screenshots, CI logs, JUnit files and backup are under the current thread's
`outputs/time-correctness-2026-10-04/`, not in the repository. Temporary users,
source records and their tasks are removed after verification; original demo data
is retained. The local development stack remains running.

## Remaining Work / Honest Limits

Actual model performance remains the main blocker to marking all of Stage 4 complete.
15/32 fixed cases still fail: mostly zero task entities, some incorrect task counts.
If GLiNER returns no entities, the current pipeline returns no tasks; the new review
messages apply to created candidates, not every missed meeting in raw text.
Low confidence and a syntactically correct timestamp do not guarantee correct extraction.

The fixture must grow with subject/body variation, real anonymized examples, negative
cases and more zones. No cloud LLM, OCR accuracy evaluation, attachment extraction
from live provider emails, recurrence expansion, automatic update/cancel handling or
held-out quality study was performed here. Structured provider events still use
existing first-event normalization, not arbitrary multi-event provider payloads.
Complex shared-context conversations, date/weekday contradictions and unsupported
linguistic clock expressions need further work. Assignee assignment/calibration is
outside this stage's time-specific changes.


## 2026-10-28 边界修复

- 明确的单一来源时区（UTC、GMT、UTC 数字偏移、已识别地名或 IANA 时区）参与 API 提取结果的服务端校验；即使模型漏填来源时区，也按来源的当地时钟转换为 UTC，再由界面按用户规划时区展示。双时区内容仍保留原有模型选择与时钟证据核对。
- 普通会议文本中的 `2026-10-24 15:00-16:00 UTC` 按时间段解析，不再把 `-16:00` 当作 ISO 负偏移。带 `T` 的 ISO 时间戳保留原有偏移语义。
- 相邻的明确日期与星期不一致时，生成 `date_weekday_mismatch`，显示中英文确认提示，不自动创建会议时间块。覆盖完整中英文日期和带消息参考年份的中文月日；校验使用来源日期，避免跨时区换日导致误报。
- API 提取器共用相同的固定系统提示和校验，逐消息数据仍只放在用户消息中。来源内容仍须满足原有证据校验；没有新增外部模型或真实账号调用。

验证采用独立 Docker Compose PostgreSQL 数据库、模拟模型响应和合成账号。包括删除/撤销的状态保留、UTC/固定偏移、日期星期冲突、前端本地时间回填和提示，以及 HTTP 健康检查、模拟事件、任务接口和三个页面直接访问。


## Conflicting statements about one task

API extractors and local Qwen collect `time_evidence` as verbatim, per-task source
statements. Different dates or clocks for the same deadline/meeting require
`conflicting_time_statements` unless an explicit final correction settles them.
A reminder or a later mention alone does not supersede an earlier time; proposed,
conditional and question-form changes remain uncertain. Separate tasks, milestones,
meeting start/end ranges and equivalent timezone representations are not alternatives.

The model identifies semantic relationships; a deterministic guard compares known
dates/times and checks correction wording and the replacement date. Unknown wording
still depends on model judgement. Evidence and corrections must occur in the supplied
source. Invalid evidence fails extraction, rather than becoming an empty success.
Retained plain-text reply history is separate context: task evidence must still come
from the current message, preventing history-only task creation. Historical relative
dates are never anchored to the current reply's timestamp. This does not fetch other
emails or reconstruct quoted HTML already omitted by a provider's normalizer.

Unresolved conflicts persist the quotes in `time_interpretation.time_conflict_evidence`,
clear all selected times (including provisional meeting starts), and enter review with
no calendar block. Task details, Important/calendar rows and meeting review display
those quotes. Confirming a date/time clears the temporal reason and active warning,
while the previous interpretation remains in the audit metadata. New rules apply on
new extraction or explicit reprocessing; existing tasks are not silently rewritten.

Regression cases include repeated Chinese day-of-month requests, explicit rejection,
clock changes, tentative revisions, month rollover, valid ranges, equivalent instants,
unrelated tasks, retained reply context, authenticated ingestion and manual confirmation.
Provider responses in these tests are synthetic, not live model acceptance tests.
