# Duplicate resolution and account identity

Stage 5, verified locally on 2026-10-04. This prepares the connection data model;
it does not implement real OAuth token exchange, token storage or provider fetches.

## Resolution contract

`POST /api/v1/duplicate-candidates/{id}/resolve/` requires a logged-in user.
Input: `action` (`merge`, `use_as_update`, `keep_both`) and `target_task_id`.
The target ID must be an integer identifying one of that candidate's two tasks.
Both tasks, their evidence sources, time blocks and the candidate must belong to
the current TaskFlow user. An unrelated ID is rejected without making changes.

- `merge`: retain the target ID, content and schedule. Fill an empty description
  from the source. Only if the target has no deadline, civil date or time block,
  adopt the source's time and its interpretation. Combine source evidence.
- `use_as_update`: retain the target ID, replace its title, description, priority,
  deadline/date, assignee, confidence and time interpretation with the source's
  values, replace its time blocks, and combine evidence.
- `keep_both`: do not archive either task; record this human decision for the pair.
  Other pending candidates and genuine scheduling/rest conflicts remain.

For compatibility, omitted target IDs retain the old default direction: keep-both
returns `match.task`, while merge/update retains `match.candidate_task`.
The frontend always sends an explicit target. Its confirmation dialog names both
IDs, shows their times, and distinguishes the retained task from the archived task.
Cancel and Escape do not submit a decision.

Merge/update archives the source using `dismissed` and `merged_into`, not a hard
delete. Attempts to edit that archived source return HTTP 409. A completed target
stays completed; resolution does not automatically reopen completed work.

An identical repeated action and target is idempotent while the retained task
remains active. A conflicting action/direction, superseded candidate or archived
endpoint returns 409. Foreign candidates return 404 through the API; the service
also validates ownership independently. Success returns `resolution` and the
refreshed `target_task`.

## Review reasons and multiple candidates

Review reasons associated with a discarded schedule are not copied to the target.
When time is adopted, its temporal uncertainty is retained. Rest conflicts are
recomputed against the final actual time blocks, not inherited as stale flags.
A deadline or date alone creates no occupied block and no rest conflict.
`possible_duplicate` is derived from outstanding active, user-owned pairs.

Each unordered pair has one PostgreSQL unique constraint, preventing A/B and B/A
from becoming separate questions. Both endpoints receive a pending indicator.
Keep-both decisions are not reopened by later detection.

When A merges into B, unresolved A/C is superseded and transferred to B/C; it is
not treated as if the user also approved merging C. Existing B/C keep-both
decisions remain intact. Transferred reasons include `related_after_merge` and
retain the original heuristic score; this is not a new model-confidence estimate.
Editing a task re-checks its outstanding pairs and retires no-longer-matching
questions. Automatically retired pairs may reopen if subsequent edits make them
match again. Dismissing a task retires its pending questions and refreshes the
other endpoints' indicators.

Business task creation, updates, extraction writes, detection, resolution, rest
rule changes and time-zone-driven rest resets use
a transaction-scoped PostgreSQL `NO KEY UPDATE` lock on the owner row. This
serializes the duplicate graph within an account without a global lock. Resolution
also locks its candidate and task rows in ID order. Future writers must use these
services; arbitrary direct ORM/admin updates are not covered by this protocol.

## Evidence and audit

Evidence from distinct RawItems remains separately linked to the retained task.
If both tasks cite the same RawItem, distinct excerpts are combined instead of
discarding one. RawItems and their connections are not deleted by resolution.
The task detail displays all evidence, with source labels and RawItem IDs.

`AuditEvent(action="duplicate_resolved")` records the user, action, source/target
IDs, before/after content, times, reasons and evidence snapshots. Candidates store
their `resolved_target`. Audit records contain private excerpts/descriptions and
must be included in future access/retention policies. There is no public audit
API or automatic undo workflow in this stage.

## Connection identity

Connection uniqueness is `(user, provider, account_namespace, provider_account_id)`.
`identity_kind` distinguishes `mock`, `provider`, and an unverified `placeholder`.
Display names and email labels are not identity keys. Provider IDs are opaque,
case-sensitive platform identifiers, not user-entered connection claims.

`get_provider_connection()` is an internal adapter boundary requiring a verified
platform response. It is not a public account-creation API. Provider rows require
a nonempty stable account ID. Outlook/Teams also require a tenant namespace, and
Slack requires a workspace namespace. One user's connection cannot be reused by
another TaskFlow user, even if both connect the same external account.

The connection list returns all owned accounts. The frontend renders one card per
connection ID, without collapsing Gmail accounts or implicitly bundling Outlook
and Teams. Actions address the selected connection only. Cross-connection
duplicate matching is permitted inside one TaskFlow user, never across users.

Default mock connections use the reserved namespace `taskflow:mock` and ID
`default`. Manual imports deliberately use these, not the first real account for
a provider. Demo controls/events cannot alter or ingest into provider-identity
connections. True account discovery/binding during OAuth belongs to the next
integration stage and has not been verified against a live provider.

## Migration and verification

- `integrations.0002_account_identity` keeps existing connection IDs and relations.
  Legacy demo connections receive reserved mock identities; unverified connections
  remain placeholders rather than guessing stable IDs from email/display names.
- `work.0011_duplicate_resolution` adds retained-target/archive links and the
  unordered-pair constraint. Inverse legacy rows are consolidated with their
  removed decision metadata recorded in `duplicate_pair_migrated` audit events.
  Contradictory legacy decisions are not silently guessed. Inspect these audit
  events manually if such legacy data exists; archived endpoints do not become
  active tasks merely because a migration found a contradiction.
- A development database backup was taken before migration outside the repository.
  Its archive table of contents was checked; a full backup restore was not tested.
  Restoring old per-provider uniqueness after adding multiple accounts is not a
  safe automatic rollback. Stop writers and use an inspected backup/migration plan.
- Full isolated PostgreSQL suite: 276 passed. Frontend: 43 passed. Dependency,
  Django, migration, lint, type and production-build checks passed locally.
- Threaded tests cover inverse detection, simultaneous creation, replay/opposite
  decisions, two sources into one target (including shared RawItems), concurrent
  stale patches, rest-refresh races, and simultaneous account registration. Nine
  concurrency scenarios passed five repeated runs each (45 passes), without the
  early test-harness connection-teardown warning. Thread-local test connections
  are now explicitly closed. These runs are recorded separately from the full suite.
- Browser checks used disposable synthetic accounts: three messages reduced to
  one task, all three evidence excerpts remained, the final rest conflict remained
  and duplicate indicators cleared. Separate same-platform accounts and individual
  actions were checked at desktop and mobile sizes. Test data was removed afterward.

Local reports/backups/screenshots are under the thread's
`outputs/duplicates-connections-2026-10-04` folder and are not repository assets.
Hosted enterprise CI and live provider account binding remain unverified.

## Known limits

Detection is still a title/link/time heuristic scanning the latest 200 other tasks,
not semantic cross-mail understanding or a guarantee that all duplicates are found.
Account-scoped serialization favors correctness over peak same-user throughput;
there has been no production load test. Recurring invitation updates/cancellations,
real provider synchronization and automatic rescheduling are outside this stage.
The existing frontend bundle-size warning and dependency advisories remain.
