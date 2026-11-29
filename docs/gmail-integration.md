# Stage 6: Gmail read-only integration

## Status and acceptance boundary

Implemented locally: authorization-code OAuth with PKCE, one-use session-bound
state, verified Google `sub` account identity, encrypted credentials, refresh,
revocation/retry, bounded initial mail sync, Gmail history sync, durable queue
delivery, owner-scoped ingestion, and per-connection UI status.

The original Stage 6 used mocked Google HTTP responses. Gmail has since been
authorized and synced against the real local account; see the current
[multi-source verification record](multi-source-integration.md). Gmail and Outlook
now read Inbox only, with bounded initial lookback and scoped incremental sync.
Gmail's Inbox can still include Promotions and Social categories, so common
task-extraction filtering remains enabled. Other integrated sources and their
remaining live-validation limits are documented in that record. Cloud LLMs are
not added here.

## Operator configuration

1. Create a Google Cloud project and enable the Gmail API.
2. Configure Google Auth Platform branding/audience and create a **Web application**
   OAuth client. For a testing application, add the intended Google account as a
   test user. A Workspace administrator may still restrict authorization.
3. Register this exact redirect URI for the default local setup:
   `https://localhost:5174/api/v1/oauth/gmail/callback/`.
   Scheme, host, port, path and trailing slash must match exactly.
4. Put `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` in the ignored
   local `.env`, not in `.env.example`, source code, screenshots or chat.
5. Generate a Fernet encryption key locally, then put it in
   `SOURCE_TOKEN_ENCRYPTION_KEYS`. Do not use a password or the Django secret as
   the encryption key. A key can be generated with this local command after
   building the backend image:

   ```powershell
   docker compose run --rm --no-deps backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   The output is a secret. Keep it outside Git and retain a separate protected
   backup; losing it makes stored grants unreadable.
6. Set `SOURCE_OAUTH_REDIRECT_URI` to the registered URI. Open TaskFlow using the
   **same origin**, `http://127.0.0.1:5173`, before authorization. Do not switch
   between `localhost` and `127.0.0.1`: their session cookies differ. The start
   endpoint rejects a mismatched browser origin rather than returning a flow
   that will lose its session on callback.
7. Use a non-default `DJANGO_SECRET_KEY`. Start/recreate all app services so the
   backend, worker and beat share the OAuth/encryption configuration:

   ```powershell
   docker compose up -d --build
   ```

For a non-Docker Python environment, install both `backend/requirements.txt` and
`backend/requirements-sources.txt`. The latter is installed separately in the
development Dockerfile so source dependency changes do not redownload AI weights.

Optional settings:

| Name | Default | Meaning |
| --- | --- | --- |
| `GMAIL_INITIAL_SYNC_DAYS` | 7 | Recent mail window, clamped to 1-30 days |
| `SOURCE_SYNC_INTERVAL_SECONDS` | 300 | Scheduled polling interval, minimum 60 seconds |
| `SOURCE_SYNC_PAGES_PER_RUN` | 5 | Maximum pages per batch, clamped to 1-10 |
| `SOURCE_TOKEN_ENCRYPTION_KEYS` | empty | Newest Fernet key first; older keys allow rotation |

Local HTTP callbacks are only allowed with Django DEBUG on and a loopback host.
This is local development, not a production deployment guide. Production requires
HTTPS, secure cookies, an exact proxy/callback configuration, durable storage,
privacy/retention policies and provider approval appropriate to the audience.

## Authorization and identity

Scopes are `openid`, `email`, and Gmail read-only. Calendar/write/send/delete
permissions are deliberately not requested.

The demo Google card is an **entry point** for adding an account. It is never
converted into a real connection and never receives provider tokens. After code
exchange, the adapter obtains the Google stable `sub` through the fixed HTTPS
userinfo endpoint, verifies Gmail access, and gets/creates the connection by
`(TaskFlow user, gmail, empty namespace, Google sub)`.

Selecting an existing real card to reconnect must return that same `sub`.
Selecting a different account does not overwrite its credentials. Starting from
the demo entry point can add a second Google account. Reconnecting the same
account retains its cursor and replaces its grant revision.

State references an expiring database OAuthAttempt and is signed, bound to the
authenticated TaskFlow user and browser session, consumed once under a row lock,
and paired with an encrypted PKCE verifier. Denial also consumes the attempt.
The browser returns to `/connections` without an authorization code in that URL.
Expired attempt rows are removed by the recovery task after one day.

Credentials are in a separate one-to-one table, encrypted with Fernet/MultiFernet.
The encrypted plaintext also carries connection/user IDs; moving ciphertext to
another row fails ownership validation. Neither credentials, verifier, nor tokens
are exposed in connection JSON. `config` output is restricted to demo/label keys.
The code does not rely on a signed JWT merely being decoded: it uses the bearer
token against Google's HTTPS userinfo endpoint to resolve the account.

OAuth library debug logs are disabled and Django callback query logging redacts
`code`, `state`, and `error_description`. A deployed reverse proxy must independently
omit/redact callback queries; application filtering does not control proxy logs.

## Sync contract

`EventEnvelope -> RawItem -> existing extraction queue -> Task + TaskEvidence`
is preserved. Receiving a mail is not equivalent to successfully extracting a
task. Extraction/queue failures remain visible/retryable through Imports.

Initial sync captures the profile history ID before listing mail, reads the
bounded recent window, and retains pagination state. Subsequent sync uses
`history.list` with `messageAdded`, then fetches each message in `full` format.
Each batch is bounded; continuation is scheduled sooner than the ordinary poll.

The cursor only advances after all referenced messages in a page have been
saved. A failure partway through a page replays that page. Persisted
`(connection, gmail:message:<id>)` prevents a second RawItem/task creation for the
same Gmail message in that connection. Distinct Gmail accounts are separate
sources; possible task duplicates still use Stage 5's same-TaskFlow-user review,
not automatic cross-account or cross-user merging.

Plain MIME text is preferred over the HTML alternative. HTML fallback is parsed
as text, not rendered. Subject, sender, recipients and timestamp are normalized;
the raw metadata contains selected message/label identifiers, not authorization
headers or the entire HTTP response. Attachments are **not downloaded**, and this
adapter does not read `.ics` attachments or Google Calendar events. Manual `.ics`
import remains a separate existing feature. Non-UTF-8 MIME charsets are not fully
covered yet.

A removed message (404) is skipped. Source deletion, label edits and sent-message
updates do not automatically delete or reschedule TaskFlow tasks. The recent
window can include sent mail; automatic task classification remains the existing
extractor's responsibility and is not guaranteed to understand every email.

An expired Gmail history cursor falls back to a bounded recent-window resync,
not a complete mailbox rebuild. A persistent warning records that older changes
may be missing. This warning is not silently cleared by a later successful poll.

## Jobs, refresh, errors and disconnect

- The committed SyncRun is the durable queue intent. Celery publication failure
  leaves it queued with a retry time; beat retries delivery every 30 seconds.
- A conditional unique constraint allows at most one active sync per connection.
  A worker claims its run once; duplicate deliveries do not import it twice.
- A grant revision and worker lease fence responses from disconnected,
  reauthorized, timed-out or replaced jobs before writing originals/cursors/status.
- Refresh and revocation lock the connection; simultaneous refreshes use one
  refresh call. An expired token refreshes before fetch; an HTTP401 gets one
  refresh-and-retry before reconnect is required.
- `invalid_grant`, revoked access or insufficient scopes mark reconnect required.
  429/quota 403 and temporary errors retry with bounded backoff. Five automatic
  attempts are allowed per run. Unexpected/invalid responses pause automatic
  polling and require manual retry; public errors contain no response body/token.
- Stalled claimed runs can recover after a 15-minute lease timeout. Old worker
  responses cannot update the replacement lease.
- `last_sync_at` advances only on a successfully persisted batch; it is **not**
  proof that extraction produced tasks, nor that an entire paginated mailbox was
  backfilled. Failed attempts retain the previous success timestamp.
- Disconnect immediately disables local access and cancels active jobs. It calls
  Google's revoke endpoint. If the provider is unavailable, encrypted credentials
  remain inaccessible in revocation-pending state so beat can retry. After remote
  revocation succeeds/already-invalid-token is confirmed, the credential is deleted.
  Existing RawItems/tasks/evidence/cursors remain; disconnect is not data erasure.
- Google revocation may invalidate the application's grant beyond this local
  connection. Another TaskFlow account using the same Google account/client can
  consequently require reauthorization; this does not grant cross-user access.

All provider URLs are fixed HTTPS endpoints, calls have connection/read timeouts,
and redirects are disabled at the HTTP transport boundary. Received responses
over 15MB are rejected after receipt; this is not a streaming memory bound.
No load or production proxy test has been performed.

## API / UI

Business session authentication and owner scoping apply to all endpoints.

| Endpoint | Method | Result |
| --- | --- | --- |
| `/api/v1/connections/` | GET | Owned accounts, authorization status, last success, latest run counters/retry time, history-gap warning; no tokens |
| `/api/v1/connections/<id>/oauth/start/` | POST | Gmail authorization URL or explicit configuration/unsupported-provider error |
| `/api/v1/oauth/gmail/callback/` | GET | One-use state validation, code exchange, account resolution, redirect to Connections; `format=json` is available for tests |
| `/api/v1/connections/<id>/api-sync/` | POST | 202 with persisted run ID/status; demo/unapproved accounts cannot real-sync |
| `/api/v1/connections/<id>/disconnect/` | POST | Disable local grant and revoke/retry; owned real Gmail connection only |

OAuth start and sync have per-user throttles. These use the current Django cache;
multiple web processes would need a shared throttle cache before public release.
The UI polls active syncs and offers reconnect, sync and confirmed disconnect on
the selected real account. Other real-provider buttons are explicitly disabled.
Demo actions remain separate and cannot operate on provider identities.

## Key rotation

1. Keep the old key; add the new key first in `SOURCE_TOKEN_ENCRYPTION_KEYS`.
2. Recreate all app services with that key list.
3. Run `docker compose exec backend python manage.py rotate_source_tokens`.
4. Verify grants can be decrypted; then remove the old key and recreate services.

The command re-encrypts credentials and unconsumed attempts without printing token
values or changing grant revisions. It locks connections like refresh/revoke do.
It is per-connection atomic, not one all-or-nothing global transaction. On failure,
keep all old keys and resolve the configuration/ownership issue before continuing.

## Live acceptance checklist (still pending)

Use a dedicated test Gmail account with non-sensitive sample messages:

1. Sign into TaskFlow and authorize Gmail; verify a new real card with the correct
   account appears, while the demo card remains separate.
2. Send a sample message containing an explicit deadline/meeting range. Sync and
   verify a RawItem in Imports, processing status, and task/evidence/calendar result.
3. Sync again; verify no second RawItem/task for the same Gmail message.
4. Send another mail; verify incremental sync fetches it.
5. Test a second Gmail account and another TaskFlow user; verify connection/token
   and data ownership. Do not manually paste tokens into the UI.
6. Disconnect/revoke; verify new reads stop, old data remain, and reconnect works.
7. Verify real consent denial/permission restriction and later token invalidation.
   Quota/timeouts and queue outages are covered by deterministic failure tests,
   not by deliberately exhausting a live mailbox's quota.

Gmail read-only is a restricted scope. A testing application's refresh grants can
expire after seven days; public access may need Google verification/security
assessment depending on data use. Do not call a local test-client success a
production approval.

## Sources

- [Google web-server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server)
- [Google OpenID Connect / stable sub](https://developers.google.com/identity/openid-connect/openid-connect)
- [Gmail synchronization](https://developers.google.com/workspace/gmail/api/guides/sync)
- [Gmail history.list](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list)
- [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)

## Verification record

On 2026-10-05 the isolated PostgreSQL suite passed 320 backend tests, including
44 Gmail-specific tests, and the frontend suite passed 49 tests. Dependency
consistency, Django checks, migration checks, frontend lint/type checks and the
production build passed. Provider HTTP responses were simulated; these results
are not evidence of real Google authorization or mailbox access.

Browser checks covered desktop (1280 x 720) and mobile (390 x 844): missing
configuration is reported without claiming a connection, reconnect-required
accounts cannot sync, unsupported providers are disabled, and the disconnect
dialog fits the mobile viewport, initially focuses Cancel, and can be cancelled.
No horizontal overflow was found in those tested views. The disposable UI account
had no Google credentials and was removed afterwards. Existing data remained at
2 users, 5 tasks, 10 raw items, 5 evidence records and 10 connections.

Final logs, JUnit reports, redacted working-tree secret-scan results and browser
screenshots were kept outside the repository. The working-tree scan found no secret matches;
it does not prove that every credential format can be detected. The development
database was backed up before the new migration; a complete restore has not been
tested. The hosted enterprise CI runner, production load/security review and live
acceptance checklist remain unverified. Existing frontend bundle-size and npm
advisory warnings are not resolved by this integration.
