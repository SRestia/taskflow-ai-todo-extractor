# Task Card Display

## Shared Rules

- `TaskTiming` and `taskDisplay` format Tasks cards/details and Calendar Day List. Week labels use the same formatter; month cells use compact time prefixes.
- Meeting ranges share AM/PM and timezone labels when possible. Cross-date ranges name both dates. Ranges spanning a timezone offset change label both endpoints.
- An exact deadline is a single `Due` instant, not an appointment. A date-only deadline retains its original calendar date. Undated work has no invented time.
- Times are converted into the user's saved planning timezone. A reliable, different source timezone is shown secondarily. User-confirmed times use the timezone of that confirmation rather than obsolete source metadata.
- Regional timezone abbreviations come from Intl, including AEST/AEDT and GMT/BST. Where Intl has no abbreviation, an offset is retained rather than inventing an ambiguous abbreviation.
- Past meetings and completed tasks are subdued. Unfinished exact deadlines remain visible as overdue. Date-only deadlines expire after their local day, not at midnight UTC.
- Normal priority is hidden on cards and details, but remains available as a Tasks board column and in filters/editors.
- Review labels follow the actual task status, including scheduled rest conflicts. Merely editing a title does not clear unresolved review reasons.

## Provenance Contract

Task evidence now includes only the owned source's sender `{name, email, is_self}` and account `{id, label, email}`. Time-block payloads also expose owned task evidence, review reasons, creation mode and time interpretation. No credential or raw provider payload is exposed. No database migration is required.

- `From you` requires a case-insensitive match to a verified provider connection email owned by the same TaskFlow user. Assignee and TaskFlow username are not identity evidence.
- Source account email is shown even for one connection, so connecting a second mailbox does not make old cards ambiguous.
- A single source with a safe HTTP(S) permalink opens its original message. Gmail URLs use `authuser=<source email>` and remove numeric `/u/` account selectors. Unknown Gmail account email falls back to local evidence.
- Multiple evidence sources open an evidence dialog listing all sources and their respective original-message links, rather than silently choosing one.
- No sender identity is invented when missing. Manual tasks have no email provenance; they show `Manually created`.
- Long names/accounts are limited to two lines with full hover titles. The evidence dialog retains the full sender/account text; long task titles wrap and clamp without changing card width.

## Known Limits

- A forwarded email's author is the forwarder. The UI intentionally displays the forwarder; it does not infer the original sender from quoted text.
- Self identity can only be recognized for mailboxes already connected to the same TaskFlow user. Unconnected personal aliases are not inferred.
- The current Gmail adapter stores the verified email in the connection display name. Other provider adapters must supply a verified account email before mailbox-specific links can be generated; stable provider IDs are not treated as email addresses.
- `authuser` selects the intended Google account but does not sign the browser into it. Google can still ask the user to sign in.
- Existing tasks lacking reliable source-timezone metadata cannot acquire it from this display change. Their stored timestamps are not reinterpreted.
- Gmail quote extraction and duplicate-task handling are unchanged by this work.

## Verification

- Backend provenance, correct Gmail account links, ownership filtering, self identity and batched query tests: `backend/tests/test_task_display.py`.
- Frontend shared formatting, DST, cross-date, deadline/date-only, source links and long text: `taskDisplay.test.ts`, `TaskDisplay.test.tsx`.
- Calendar rendering: scheduled review/rest badges, singular counts, month prefixes, deadline/meeting icons, high/urgent labels, completed ranges and confirmed-status refresh: `CalendarDisplay.test.tsx`.
- Real before/after screenshots use the same existing task on 2026-10-08 in Australia/Sydney. Responsive overflow checks include desktop, phone and isolated synthetic long-name/long-title fixtures, without editing real mail/task records.
- Original Gmail links are validated without navigating to private mail. Clicking and browser Google-session behavior remain a user-operated acceptance step.
