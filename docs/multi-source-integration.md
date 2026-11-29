# User manual

The English illustrated manual is available in the application sidebar under **Manual** (`/manual`), with provider links from Connections. It uses native React chapter pages, the application's theme and a single page scroll, with an overview, chapter selector and previous/next links. The standalone `/guides/connect-accounts/index.html` URL remains available before sign-in and for printing. Edit that printable HTML source, then run `npm run manual:generate` in `frontend` to regenerate the native chapter content (also done automatically before builds). Google, Slack and Zoom screenshots use English interfaces; Microsoft screenshots remain pending. This document retains implementation and operations details.

# Main-app read-only source integrations

The main Django/React application implements Gmail, Microsoft Outlook mail, Slack channel messages, and Zoom scheduled meetings plus available Zoom-generated cloud transcripts. These use the Connections page, authenticated application users, encrypted credentials, Celery polling, and the same evidence/extraction pipeline. The standalone `*-api-spike` applications remain separate experiments; their connections are not automatically imported into TaskFlow.

As of 2026-10-06, all four real connections are simultaneously `authorized` and `connected`; each latest sync run is `finished` with no error. Gmail's 38 real messages completed processing (19 `processed`, 19 `ignored`, zero failed or pending). Microsoft, Slack, and Zoom returned no content in the observed sync windows. This verifies real authorization and API connectivity, but does not establish complete four-source content-extraction quality or live Zoom transcript processing.

## Included data and permissions

| Connection | Read-only data | OAuth permissions |
| --- | --- | --- |
| Google / Gmail | Recent Inbox mail and incremental Inbox messages | `openid`, `email`, `https://www.googleapis.com/auth/gmail.readonly` |
| Microsoft Outlook | Recent Inbox messages through Microsoft Graph | Delegated `openid`, `profile`, `offline_access`, `User.Read`, `Mail.Read` |
| Slack | Public/private channels accessible through the authorizing user's channel membership; recent channel messages | **User Token Scopes** `channels:read`, `channels:history`, `groups:read`, `groups:history` |
| Zoom | The user's hosted scheduled meetings; recent cloud recording transcript files when available | `user:read:user`, `meeting:read:list_meetings`; additionally `cloud_recording:read:list_user_recordings` for transcripts |

Google Calendar, Microsoft Calendar, Teams, Slack direct messages and thread-reply traversal are not implemented by these main-app adapters. No source messages, meetings, or recordings are created, edited, or deleted. Slack never joins channels or posts messages. See the [Microsoft message endpoint](https://learn.microsoft.com/en-us/graph/api/user-list-messages?view=graph-rest-1.0) and [Slack OAuth flow](https://docs.slack.dev/authentication/installing-with-oauth/).

Mail reads are Inbox-only, not all-mailbox reads. Existing all-mail cursor state is replaced by a bounded Inbox resync, retaining stable event IDs for deduplication. Gmail checks the current `INBOX` label before ingestion and follows newly added Inbox labels as well as new messages. Outlook pages remain confined to `/me/mailFolders/inbox/messages`; its received-time watermark is not full folder-move reconciliation, so moving an older message into Inbox after the watermark can be missed. Gmail Inbox includes categorized tabs such as Promotions and Social, so task filtering still runs after ingestion. Inbox does not mean Gmail Primary or Outlook Focused only.

The model-independent filter rejects optional prize/feedback surveys and informational terms updates, while retaining assigned/mandatory surveys, bills and requested policy acceptance/signature. A second shared check removes obvious no-reply/contact-footer pseudo-tasks from model output without discarding independent tasks in the same email. These rules apply to current local models and future providers registered through the common router.

## Local configuration and callbacks

Keep real client credentials and encryption keys only in the ignored local `.env` or an operator-managed environment. `.env.example` contains placeholders, not working credentials. Do not copy provider tokens, application secrets, or raw account responses into documentation, screenshots, commits, or test fixtures.

Shared settings:

- `SOURCE_TOKEN_ENCRYPTION_KEYS`: comma-separated Fernet keys, newest first; preserve old keys while rotating encrypted credentials.
- `SOURCE_SYNC_INTERVAL_SECONDS`: ordinary automatic polling interval, default and minimum 60 seconds; manual sync is also available subject to provider throttling and active-run checks.
- `SOURCE_SYNC_PAGES_PER_RUN`: bounded work per run, default 5 pages.
- `GMAIL_INITIAL_SYNC_DAYS`: initial Gmail lookback, default 7 days.
- `SOURCE_INITIAL_SYNC_DAYS`: initial Microsoft/Slack lookback, default 7 days.
- `CSRF_TRUSTED_ORIGINS`: include the actual application origin used by the browser.
- `CELERY_WORKER_CONCURRENCY`: local Compose worker process count, default 2.
- `CELERY_WORKER_MEMORY_LIMIT`: Compose worker memory ceiling, default `6g`.
- `CELERY_WORKER_CPUS`: Compose worker CPU limit, default `4.0`.

The UI's status requests every 2–3 seconds read TaskFlow's local API; they do not trigger external provider polling. Automatic source sync runs approximately every 60 seconds when eligible, and Gmail pagination continuation is also scheduled after 60 seconds. A sync run may perform multiple HTTP requests to fetch pages, message bodies, identity data, or transcript files. The interval is not a promise of one external HTTP request per minute. Slack has the stricter history pacing described below; errors and provider retry delays can postpone any source.

The local worker previously inherited 32-way concurrency from the host CPU count and exhausted memory while loading model workers. Compose now defaults to 2 worker processes, a `6g` hard memory limit, and 4 CPUs, with `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, and `OPENBLAS_NUM_THREADS` limited to 2. Docker recovery and rebuild succeeded: all six containers were running, with PostgreSQL and Redis healthy. The two-process worker was observed at approximately 3.43 GiB before the new hard limit was applied; this is an observed snapshot, not a bound on future memory usage. Adjust the worker settings for available RAM and workload.

Provider configuration:

| Provider | Settings | Callback path |
| --- | --- | --- |
| Gmail | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `SOURCE_OAUTH_REDIRECT_URI` | `/api/v1/oauth/gmail/callback/` |
| Outlook | `MICROSOFT_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_SECRET`, `MICROSOFT_OAUTH_TENANT_ID` (default `common`), `OUTLOOK_OAUTH_REDIRECT_URI` | `/api/v1/oauth/outlook/callback/` |
| Slack | `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `SLACK_OAUTH_REDIRECT_URI` | `/api/v1/oauth/slack/callback/` |
| Zoom | `ZOOM_OAUTH_CLIENT_ID`, `ZOOM_OAUTH_CLIENT_SECRET`, `ZOOM_OAUTH_PUBLIC_CLIENT`, `ZOOM_OAUTH_REDIRECT_URI` | `/api/v1/oauth/zoom/callback/` |

The main Zoom adapter uses `ZOOM_OAUTH_CLIENT_ID` and `ZOOM_OAUTH_CLIENT_SECRET`; older `ZOOM_CLIENT_ID` / `ZOOM_CLIENT_SECRET` placeholders do not configure this adapter. Leave `ZOOM_OAUTH_PUBLIC_CLIENT` blank and the mode follows the secret: confidential with a secret, public (PKCE) without one.

Register the **exact** callback with each provider. Start OAuth from a signed-in application page on the same scheme, host, and port as its callback. `http://127.0.0.1:5173`, `http://localhost:5173`, and `https://localhost:5174` are different origins; mixing them can lose the session or fail the OAuth origin check.

If a configured provider uses another allowed local origin, the connection entry now directs the browser safely to that application origin first. Sign in there if needed, then press the authorization button again. The app does not carry an OAuth attempt across origins or relax session/state checks. The app switches `127.0.0.1` addresses to `localhost` before loading, so register every callback on `localhost`, never `127.0.0.1`.

For all four connections within one browser session, use the optional local HTTPS gateway at `https://localhost:5174` and configure every callback with that prefix, for example `https://localhost:5174/api/v1/oauth/zoom/callback/`. Include that origin in trusted CSRF origins. Slack requires an HTTPS redirect. Start the gateway with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-local-https.ps1
```

It requires a local certificate trusted by the browser and does not install a CA. See [local HTTPS setup](local-https.md). The ordinary app remains available at port 5173; choose matching HTTP callbacks for providers that support them if using that origin instead. Recreate backend, worker, and beat containers after changing their environment.

## Provider setup and operational differences

Gmail uses a Google OAuth web application and read-only Gmail consent. Its detailed operator checklist, history cursor recovery and encrypted-key rotation are in [Gmail integration](gmail-integration.md).

Microsoft uses a delegated web application registration and the callback above. Choose supported account types consistent with `MICROSOFT_OAUTH_TENANT_ID`. Tenant policy can require administrator approval. Disconnect deletes TaskFlow's local encrypted credentials and stops its polling; it does **not** revoke the Microsoft account's consent remotely. Remove the app separately from the account's application-consent settings when needed.

Slack uses OAuth v2 **user** scopes, not a bot-only grant. Install or authorize the app in the intended workspace. Workspace policy may require an administrator. Polling reads channel history in pages of 15 and retains a timestamp watermark until pagination completes. TaskFlow conservatively limits Slack to one page per run, schedules continuation after 60 seconds, and makes manual sync respect the next allowed sync time. The generic page budget does not override that restriction. Slack documents a one-request-per-minute history limit for affected commercially distributed non-Marketplace apps; internal/customer-built and Marketplace apps have different limits. [Slack history limits](https://docs.slack.dev/reference/methods/conversations.history/)

Zoom uses a **General App**, managed by individual users. Add the three scopes above in the Marketplace app. Identity and meeting scopes are mandatory; missing recording entitlement or permission produces a transcript-unavailable state while scheduled meetings keep syncing. A General App requires an existing Zoom account with developer permissions. Server-to-server OAuth is not implemented by this adapter. [Zoom app setup](https://developers.zoom.us/docs/integrations/create/)

`ZOOM_OAUTH_PUBLIC_CLIENT=true` uses public-client PKCE and does not require a secret. Configure the actual public client ID from the Marketplace, not the ordinary confidential client ID. Zoom permits numeric-loopback HTTP callbacks for eligible PKCE/native clients. Set the flag to `false` for confidential client credentials, and configure the secret and HTTPS callback. Public-client authorization and refresh succeeded against the real Zoom account on 2026-10-06. Revocation has simulated coverage but still needs live acceptance. [Zoom OAuth and loopback rules](https://developers.zoom.us/docs/integrations/oauth/)

## Zoom meetings and transcripts

Scheduled meetings are read through `/users/me/meetings`, with `type=upcoming`. This feed describes hosted, unexpired scheduled meetings, not all external invitations. Listing truncates agendas to 250 characters. Meetings without a fixed start time are skipped. A separate Zoom endpoint named `upcoming_meetings` includes invitations but only the next 24 hours; TaskFlow does not substitute it for the hosted-meeting feed. [Zoom meeting endpoints](https://developers.zoom.us/docs/api/meetings/)

After meeting pages, the adapter checks approximately the last 30 UTC calendar days of `/users/me/recordings`. It downloads only completed `audio_transcript` artifacts with VTT or TXT extensions. Cloud recording requires the appropriate Zoom plan and enabled recording/transcription settings; an account with scheduled meetings may have no transcripts. A missing transcript is reported as unavailable, never replaced with an invented meeting summary. List-recording responses provide the download URL; Zoom documents OAuth Bearer authorization for those downloads. [Zoom recording API](https://developers.zoom.us/docs/api/meetings/), [download authorization](https://developers.zoom.us/docs/api/using-zoom-apis/)

Downloads accept only HTTPS Zoom-owned download URLs, validate redirects, do not forward Bearer tokens to a different host, and stop at 2 MiB. They never download or transcribe audio/video. Meeting-host URLs, embedded join passwords, tokens, and full provider payload dumps are excluded from persisted source metadata.

The local transcript route preserves source cue timestamps and speaker evidence, extracts task candidates in chunks of at most 1,200 characters, and limits work to 256 chunks. Oversized utterances or transcripts fail visibly before partial tasks are saved. The source remains available as a RawItem. The extraction summary is selected source excerpts plus processing counts, not an abstractive LLM meeting summary. Mock extraction is deterministic; GLiNER is a local entity model with finite context and imperfect action/deadline recognition. These tests do not establish general meeting-understanding accuracy.

## Evidence, updates, isolation, and retries

Every real source follows `provider -> EventEnvelope -> RawItem -> ExtractionResult -> Task / TaskEvidence`. Business API access and worker ingestion require the expected application user. OAuth state is short-lived, single-use, provider-bound, and tied to the initiating session. Refresh/disconnect and sync writes check the active credential revision and synchronization lease.

The idempotency key remains `(connection, event_id)`. One RawItem can create multiple tasks. `content_hash` is an aid for comparison, not a uniqueness constraint. Zoom content revisions receive distinct source event IDs while identical polls deduplicate. Source revisions do not automatically overwrite or cancel existing tasks; review and duplicate resolution remain explicit. Mail/message edits, deleted messages, canceled meetings, and deletion of old transcripts are not a complete remote-to-local reconciliation system.

Pages are checkpointed after successful ingestion. Expired Zoom pagination restarts safely, and its final cursor retains transcript availability counts. Temporary errors and 429 responses retry with bounded delays. Permission and authorization failures are surfaced per connection; a failed provider does not stop the other accounts. Zoom recording permission/license restrictions are handled separately so its meeting metadata remains usable.

## Verification record and remaining live acceptance

The latest recorded full backend run on 2026-10-06 passed **394 tests** using PostgreSQL. The frontend passed **104 tests** and its production build; the recorded local HTTPS proxy run passed **2 tests**. These are dated verification results. Automated provider tests simulate external HTTP. Coverage includes four-provider polling, ownership boundaries, OAuth state reuse/cross-provider rejection, safe application-origin navigation, failure isolation, deduplication, Zoom transcript limits/evidence, and unavailable-recording handling.

| Source | Recorded live result | Still required |
| --- | --- | --- |
| Gmail | Real sync received 38 messages; all finished: 19 processed, 19 ignored, 0 failed, 0 pending | Review extracted tasks against source content; processing success is not proof of semantic accuracy |
| Zoom | Real authorization and public PKCE refresh succeeded; APIs returned 0 upcoming meetings and 0 recordings/transcripts | A real scheduled meeting and a completed recording with generated transcript, then task/evidence/calendar verification; live disconnect |
| Microsoft | Personal account authorized and real sync finished successfully; 0 messages in the recent 7-day window | A known in-window message and its task/evidence verification |
| Slack | Real authorization and sync succeeded; 0 recent channel messages observed; further channel pages may remain | Complete any remaining pagination and verify a known channel message through extraction |

All four connections were observed authorized/connected together, with their latest runs finished and empty errors. Complete the outstanding content checks with known source data and continue observing provider failure isolation. The main remaining Zoom prerequisite is a real recording with a Zoom-generated transcript on the user's account. Record outcomes without storing secrets or sensitive meeting/mail contents. An empty successful API response does not establish content extraction quality or transcript availability, and these results are not comprehensive acceptance.
