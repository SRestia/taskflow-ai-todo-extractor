# Business Authentication and User Isolation

Local verification date: 2026-10-04. This extends the recorded development
baseline; it does not establish production readiness or verify hosted CI.

## Implemented

- Username/password registration and sign-in. Django validates passwords and
  stores hashes, not plaintext. Registration cannot grant staff/superuser access.
- Database-backed Django sessions, HttpOnly session cookies, SameSite=Lax.
  Secure cookies default on when DEBUG is off.
- Explicit CSRF checks on anonymous login/registration and all authenticated
  unsafe business requests. The client prefers the latest CSRF cookie to avoid
  concurrent bootstrap/tab rotations leaving a stale in-memory token.
- Public health and session bootstrap; all business routes require login.
  Anonymous business requests receive 401. Foreign object IDs receive 404.
- Task, calendar, Day List, imports, connections, time-zone preferences, rest
  rules and duplicate resolution are scoped to the authenticated account.
- Related evidence/time blocks/duplicate candidates are checked for consistent
  ownership. Corrupt cross-account relations are hidden or rejected, rather than
  modified through a task update/merge. Task writes reject unexposed related-ID fields.
- Ingestion and extraction require an explicit expected user ID. Producers pass
  that ID to Celery; workers recheck the source connection's owner and active user
  before processing. Wrong-owner/missing-object failures are not automatically retried.
- Mock envelopes cannot submit server-side attachment paths. Trusted internal
  fixtures/adapters remain separate from the public mock endpoint.
- OAuth placeholder state is signed, bound to the user and initiating session,
  and one-time-use. This is NOT real token exchange or persistent OAuth integration.
- Logout removes the server session and immediately hides business views.
  Failed logout keeps views hidden until retry; an already expired session is
  treated as signed out.
- Account changes clear the entire query cache, remount business views, abort
  pending requests and reject late responses. Same-origin tabs are notified by
  BroadcastChannel; focus rechecks the session.
- Business/session responses are private and no-store. Frontend `/api` requests
  use the same-origin Vite proxy, credentials and CSRF headers.

## Authentication Routes

| Method | Route | Access | Input / Output |
| --- | --- | --- | --- |
| GET | `/api/v1/auth/session/` | Public | `user: {id, username}` or null; `csrf_token` |
| POST | `/api/v1/auth/register/` | Public, CSRF required | username, password, password_confirm; session payload, 201 |
| POST | `/api/v1/auth/login/` | Public, CSRF required | username, password; session payload, 200 or generic 401 |
| POST | `/api/v1/auth/logout/` | Authenticated, CSRF required | empty object; user null and fresh CSRF token |

Login and registration share a basic 20-attempt/minute throttle by REMOTE_ADDR.
It is a development safeguard, not distributed brute-force protection. Vite
proxy users can share the same backend-visible address.

## Data and Compatibility

No new model fields or migrations were needed. Existing user fields and ownership
through connection/task relations are reused. Old demo records were neither
deleted nor reassigned; new accounts start without those records or rest rules.
New demo seeds use an unusable password; existing account credentials are untouched.
Demo seeding is explicit (`SEED_DEMO=1` or the management command), not default startup.

Old queued jobs containing only a raw-item ID do not match the new worker signature.
They must be inspected and re-enqueued with a verified owner, not guessed from a
request or silently assigned to the demo account. No live queue was purged.

Ordinary accounts are isolated. Django staff/admin access intentionally follows
Django admin permissions and is not ordinary-user access.

## Acceptance Evidence

| Requirement | Result | Evidence |
| --- | --- | --- |
| Anonymous requests cannot access business data | PASS | 24 route/method cases; real HTTP proxy checks |
| B cannot read/write/dismiss/merge A's objects | PASS | Foreign-ID tests across tasks, imports, rest rules, connections and duplicate actions |
| Submitted related IDs cannot bypass ownership | PASS | Task field injection, foreign mock connection, corrupt evidence/block/candidate tests |
| Background jobs revalidate ownership | PASS | Service and Celery entry-point tests; disabled-owner test |
| Account switching removes previous user data | PASS | Frontend cache/request tests and real A -> logout -> B browser verification |
| Authentication/CSRF and session invalidation | PASS | Cookie, password hash, origin, throttle, CSRF, server-session and account-switch tests |

Final isolated PostgreSQL suite: **127 passed** (including the previous 59).
Frontend suite: **18 passed** (including the previous 7). Dependency consistency,
Django checks, migration checks, lint, typecheck and production build passed.
Tests use the lightweight CI images and mock/injected AI dependencies; they do
not evaluate real extraction accuracy. Main application images were also rebuilt.

Real HTTP smoke checks used the running development frontend proxy/backend,
PostgreSQL, Redis and Celery worker. One GLiNER import completed with one task and
its result was inaccessible to B. An earlier synthetic import was ignored rather
than extracted; this is recorded as an extraction-quality observation, not erased
by the later successful isolation check. The extraction algorithm was not changed.

Browser verification covered sign-in, sign-out, account switching, empty B task
board/calendar and sign-in/registration layout at 390x844 and desktop width 1280.
Temporary test accounts and their own records are cleaned up after verification.

Local logs, JUnit reports and screenshots were kept outside the repository.
Hosted enterprise CI remains unverified.

## Remaining Before Public Use

- HTTPS, a production application server, trusted proxy handling and production
  secrets/network configuration; the current stack still uses development servers.
- Password reset, email verification and product decisions around account recovery.
- Distributed authentication throttling/abuse controls, session lifecycle policy,
  security audit events and operational monitoring.
- Real OAuth/provider adapters and encrypted token storage; do not put credentials
  in `SourceConnection.config`, which is currently returned by the connection API.
- Standalone provider spikes are NOT protected by this business authentication.
  They must not be exposed as production source integrations.
- Durable processing-failure recording, import progress/retry UX and systematic
  extraction quality evaluation remain later stages.
- Existing frontend dependency audit findings and the ~565 KB bundle warning remain
  unresolved. These are not new authentication-test failures.
