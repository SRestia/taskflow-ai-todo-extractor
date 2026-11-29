# Processing and Feedback Recovery

## Scope and Local Validation

Stage 3 builds on the development-baseline and user-isolation work in
the canonical `5703` checkout. It does not replace the extractor, add real provider
synchronization, or publish anything to GitHub. The development database remains
in its existing Docker PostgreSQL volume.

On 2026-10-04, the isolated Docker checks passed 144 backend tests and 28 frontend
tests, plus Django checks, migration checks, frontend lint, type checking and
production build. These are local executions of the CI check scripts, not evidence
of a successful hosted GitHub Actions run. The existing dependency audit findings
and the approximately 573 kB frontend bundle warning have not been resolved here.

Runtime verification used a temporary, separate QA account, not the existing demo
user. Checks included visible processing, no-task results, queue failure and
recovery, extraction failure followed by retry on the same RawItem, restored import
selection after reload, and task-status consistency between Calendar and Tasks.
Injected publisher/extractor exceptions simulate failures; Redis was not actually
shut down. A structured calendar fixture was processed by the real worker after
automatic queue recovery. Desktop and narrow-screen screenshots are retained
outside the repository with the test reports.

## States and Failure Records

`RawItem.processing_status` distinguishes `received`, `queued`, `processing`,
`retrying`, `processed`, `ignored` and `failed`. `processed` means the extraction
produced tasks; `ignored` means it completed without actionable tasks. Neither
queued work nor a failed status request is displayed as a no-task result.

An import claim and its STARTED AIRun commit before extraction begins. Model work
runs outside the write transaction. Tasks, evidence, time blocks and the successful
result are finalized atomically. If extraction or finalization fails, partial task
writes roll back, and a separate transaction records the failed AIRun and RawItem.
This requires a functioning database; it cannot guarantee a failure record during
a database outage.

The API returns safe, generic failure messages; logs identify the RawItem and
exception class without logging imported text. AIRun retains extraction attempt
history. AuditEvent retains new queue-failure and accepted-delivery attempts, so
successful recovery does not erase the earlier failure. These histories do not
reconstruct failures that older code rolled back or deliveries made before this
instrumentation existed.

## Queue Recovery and Retry

- RawItem stores durable delivery intent, dispatch attempts and the next retry time.
- Normal asynchronous publication waits until the surrounding transaction commits.
  A rolled-back import is not published. Eager tests execute on their shared connection.
- Publisher connection/socket timeouts are bounded. Failed publication records a
  queue-stage failure and leaves delivery pending, with exponential backoff capped
  at 300 seconds. A successful send means accepted by the broker, not completed work.
- Celery Beat scans every 30 seconds. It retries pending deliveries and reclaims
  queued items stale for 5 minutes or processing leases stale for 20 minutes.
- The processing worker has a 900-second soft limit and 960-second hard limit.
  A claim token prevents superseded workers from finalizing another attempt's work.
- Extraction failures require explicit retry. They are not automatically retried
  indefinitely. Busy or terminal imports reject manual retry with HTTP 409.
- Retrying reuses the saved source and RawItem ID. Completed import processing is
  idempotent; existing task evidence is not recreated.

Recovery also works without Beat through this operator command:

```powershell
docker compose exec backend python manage.py recover_imports --limit 50
```

Migration `inbox/0003_import_recovery.py` adds the recovery fields and marks old
received/queued/retrying items as pending. It does not infer missing historical
results. A database archive was taken before migration; its archive table of
contents was validated, but a full restore rehearsal was not performed.

## Authenticated APIs

All these endpoints require a signed-in user. Mutating requests require CSRF.
IDs belonging to another user return 404; inactive owners are not processed.

| Method | Path | Result |
| --- | --- | --- |
| POST | `/api/v1/import/text/` | Saves source; returns current status, tasks and attempts, with 201 for new imports or 200 for an idempotent replay. |
| GET | `/api/v1/imports/` | Latest 50 owned import summaries, including failure stage, delivery pending and retry availability. |
| GET | `/api/v1/imports/{id}/` | Current summary, non-dismissed tasks, extraction attempts and queue-delivery history. |
| POST | `/api/v1/imports/{id}/retry/` | Retries the saved source if eligible; returns its current detail or 409 if not eligible. |

Text import accepts an optional UUID `request_id`. Reusing it with the same source
is idempotent within that source connection. Reusing it with different content or
subject returns 409. The frontend retains this ID for uncertain network retries
of the current form; it does not persist the ID across reloads. Recent imports are
the recovery entry point after reload. This is transport deduplication, not semantic
merging of different messages about the same meeting.

## Frontend Feedback and Consistency

Import selection is stored in the URL. Its detail polls every 2 seconds while
pending. The signed-in application also checks recent imports every 2 seconds
while one is pending, otherwise every 30 seconds. Terminal changes refresh work
queries. Query errors have explicit refresh/retry controls; action failures keep
the server state and show an error instead of claiming success.

Shared invalidation covers Tasks, every cached Calendar range, every Day List
date, recent imports and selected import details. It runs after task mutations,
including uncertain failures where the server might have accepted the operation.
Connections bulk actions wait for all operations to settle before reporting partial
failure and refreshing. Preference changes affecting conflicts refresh work views.
BroadcastChannel refreshes other same-origin tabs; the existing session boundary
continues to clear data when accounts change.

This uses polling, not push notifications. It does not guarantee immediate updates
across devices or inactive tabs. History lists only the latest 50 imports. Task
editing or dismissal changes an import's current active task list, but does not
rewrite its historical processing outcome to `ignored`.

## Regression Coverage and Remaining Limits

The 17 import-recovery backend cases cover failure persistence, task rollback,
queue backoff/recovery, stale leases, token supersession, retries, no-task results,
owner isolation, request-ID replay, inactive owners and publication after commit.
The existing async ingestion test uses a transactional database fixture so the
commit hook is genuinely exercised. New frontend tests cover polling, restored
selection, request failures, retry controls, file errors and work-query refresh.

Runtime GLiNER extraction returned no tasks for a synthetic actionable budget
sentence. Processing feedback correctly reports that outcome, but this remains an
extraction-quality false negative, not a solved Stage 3 problem. Structured calendar
timestamps did produce a task. Automated tests use deterministic providers and do
not establish real-world extraction accuracy. No cloud LLM was added.

Remaining work includes extraction evaluation, real provider fetch/token handling,
operational metrics, configurable data retention, production storage/security and
public deployment. This stage adds recovery while PostgreSQL/Redis/worker services
are functioning; it is not a guarantee of delivery during arbitrary infrastructure
failure, nor a substitute for backups and monitoring.
