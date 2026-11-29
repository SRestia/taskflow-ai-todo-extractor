# Edge Cases by User Story

Status as of 2026-10-06 (commit after `92b2252`). Compiled by reading the backend, frontend, tests and docs. Each
item names where it lives in the code and, when one exists, the test that covers it. Tests are in `backend/tests/`
unless they end in `.test.ts(x)` (frontend, next to the component).

- **Handled** means verified in code. "No test" marks behaviour that is implemented but not covered automatically.
- **Not handled** items carry a severity: **High** (wrong data, stuck state or security), **Medium** (confusing or
  lossy for normal use), **Low** (rare or cosmetic). "Not verified" marks items inferred from code but not reproduced.
- **✅ Implemented** marks a risk from this list that has since been fixed, with the date and covering tests.

## Top open risks

| # | Risk | Severity | Where |
| --- | --- | --- | --- |
| 1 | ✅ **Implemented 2026-10-06.** ~~Tasks with `rest_time_conflict` or a recurring / updated / multi-day invite reason can never leave Needs review.~~ A "I know, keep it anyway" button (task detail and meeting review) accepts these reminders: the task returns to Todo and leaves the queue, and re-checks (choosing Todo, editing the title, changing rest rules) no longer bring the reminder back. The acceptance is tied to the task's schedule, so moving the meeting reviews it again. Time-uncertainty reasons still need a confirmed time. | ~~High~~ | `POST /api/v1/tasks/<id>/acknowledge-review/`, `Task.review_acknowledgement` (migration `work.0013`), `work/services/review.py` `is_acknowledged`, `test_review_acknowledgement.py`, `TasksPage.test.tsx` "offers keep-anyway only for reminders that confirming a time cannot clear" |
| 2 | Auto-follow device time zone archives every rest rule on each zone change; two devices in different zones flip the server zone and archive rules on every load. | High | `AppShell.tsx:76-83`, `api.py:74-89` |
| 3 | The model is not told who the user is, so other people's action items in meeting transcripts and group channels become the user's tasks. | High | `deepseek_text.py:158-171`, `processing.py:124-129` |
| 4 | ✅ **Implemented 2026-10-06.** ~~Failed extractions are never retried automatically and the specific cause (e.g. DeepSeek balance, bad key) is replaced by a generic message.~~ Engine and network failures now retry automatically after 2 min, 10 min, 30 min, 1 h, 3 h and 6 h, then wait for a manual retry. The DeepSeek cause (balance, rejected or missing key, unavailable) is shown on the import together with the next retry time, and on the Connections engine panel. Content errors (transcript limits, invalid calendars) are not retried. | ~~High~~ | `work/services/processing.py` (`AUTO_RETRY_DELAYS`, `failure_message`), `test_extraction_auto_retry.py`, `ImportPage.test.tsx` "shows the engine's failure cause and when it will retry automatically" |
| 5 | ✅ **Implemented 2026-10-06** (reproduced first: the quoted request did reach DeepSeek). ~~Quoted thread history is sent to the model.~~ Before extraction, text below the first reply header is dropped: Gmail "On … wrote:" (also wrapped) and "于…写道：", Outlook "From:/Sent:" blocks (English and Chinese), "-----Original Message-----". HTML `<blockquote>` history is skipped. Forwarded mail, `Fwd:` subjects and pasted emails that start with headers are left whole. The saved source keeps the full text. | ~~High~~ | `ai/quoted.py`, `ai/router.py`, `gmail.py` `PlainHTML`, `test_quoted_replies.py` |
| 6 | ✅ **Implemented 2026-10-06** (reproduced first: `DataError: value too long for type character varying(160)`). ~~A provider field longer than the column raises an uncaught `DataError`.~~ IDs over 160 characters become `prefix~sha256`, so redelivery still dedupes and distinct IDs stay distinct; subjects over 255 are shortened with an ellipsis; links may now be 2,048 characters (migration `inbox.0004`). Task titles and assignees are also capped to their columns. | ~~High~~ | `inbox/services/ingest.py` (`fit_to_columns`), `test_source_field_limits.py` |
| 7 | No forgot-password / change-password flow. | High for real users | `config/urls.py:46-49` |
| 8 | ✅ **Implemented 2026-10-06.** ~~AI usage "failed" counter is always 0.~~ Failed runs now record the configured engine, so they are counted, and the newest failure's message is shown on the engine panel. | ~~Medium~~ | `processing.py`, `api.py` (`last_failure`), `test_extraction_auto_retry.py::test_engine_panel_reports_the_last_failure` |
| 9 | Resolved 2026-10-31: the canonical host is now `localhost`. `index.html` redirects `127.0.0.1` to `localhost`, and every callback default is `https://localhost:5174`, matching the manual. A `.env` whose callbacks still use `127.0.0.1` loops between hosts on Add account; change those callbacks (and the provider registrations) to `localhost`. | Low | `.env.example`, `index.html:6-13` |
| 10 | No undo or restore for deleted (dismissed) or merged tasks. (Missing delete confirmations in the day panel and meeting review were fixed 2026-10-20.) | Medium | `TasksPage.tsx:20`, `CalendarPage.tsx:648`, `MeetingReview.tsx:88-90` |

---

## 1. I create an account, sign in and sign out

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| I mistype my password | Generic 401 "Invalid username or password." for wrong password, unknown or inactive user; form stays open | `accounts/views.py`, `test_accounts.py::test_wrong_password_and_inactive_users_cannot_sign_in`, `api.test.ts` "expires a business session on 401 but leaves failed login on the form" |
| My username is taken | 400 field error; a race at the database is also turned into 400 | `accounts/serializers.py:25-41`, `test_registration_rejects_duplicate_username` |
| Weak password or the two passwords differ | Django password validators and a `password_confirm` error | `test_registration_rejects_invalid_input` |
| My session expires while I'm using the app | Any business 401 clears cached data and shows sign-in; the URL is kept so I return to the same page | `lib/api.ts:64`, `SessionProvider.tsx`, `SessionProvider.test.tsx` "removes data when the session expires" |
| I open `127.0.0.1` instead of `localhost` | Redirected before load so cookies and login are shared; ports 5173 and 5174 share one login | `frontend/index.html:6-13` (no test) |
| Two tabs, two accounts | BroadcastChannel and window focus re-check the session; caches are cleared on account change | `SessionProvider.test.tsx` "revalidates an account change in another tab", "switches account when focus finds a different session" |
| Sign-out fails on the network | Data stays hidden and Retry is shown; an already expired session counts as signed out | `SessionProvider.test.tsx` "hides data if logout fails…", "treats an already expired logout session as signed out" |

### Technical edges handled
- Registration ignores `is_staff` / `is_superuser`; passwords are hashed; session cookie is HttpOnly (`test_registration_hashes_password_and_logs_in`).
- CSRF is enforced on anonymous login and register; untrusted Origin gets 403 (`test_anonymous_auth_writes_require_csrf`, `test_login_origin_is_validated`).
- Login rotates the session key (`test_switching_login_rotates_session_and_changes_identity`); logout deletes the server session (`test_login_logout_invalidates_server_session`).
- Password capped at 128 characters, username at 150, on client and server.
- Login/register throttled to 20 per minute per IP (`test_login_attempts_are_throttled`).
- The demo account has an unusable password and is only seeded explicitly.

### Not handled
- **High** – No forgot-password, change-password or "sign out other devices".
- **Medium** – Throttle is keyed on `REMOTE_ADDR`; behind the Vite proxy every user shares one IP, so one person's failures lock out everyone for a minute. No per-account lockout. Throttle cache is per process.
- **Medium** – No account deletion or data export.
- **Medium** – Sessions use Django's fixed two-week lifetime with no sliding refresh; unsaved form input is lost when it ends.
- **Medium** – Server messages (validation, throttle, "Invalid username or password.") stay English in the Chinese UI; field errors are merged into one alert.
- **Medium** – No audit events for login, failed login, registration, time zone or rest-rule changes.
- **Low** – Usernames are case-sensitive (`Alice` and `alice` can coexist); full-width Unicode usernames may register but fail to sign in (not verified).
- **Low** – `[::1]` and LAN IPs are not redirected to the canonical host. Expired sessions are never purged (`clearsessions` not scheduled).

## 2. My data is private to me

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| Someone opens the app without signing in | All 24 business route/method pairs return 401 | `test_user_isolation.py::test_anonymous_business_requests_are_rejected` |
| Another user guesses my task, import, rule or connection ID | Lookups filter by `user=request.user`, so the result is 404 and nothing changes | `test_b_cannot_use_a_object_ids` |
| A colleague signs in on my browser after me | Query cache cleared, pending requests aborted, late responses rejected | `SessionProvider.test.tsx` "clears all caches before another account signs in", `api.test.ts` "rejects stale responses…" |

### Technical edges handled
- Lists, calendar, Today, preferences and rest rules are scoped to the user (`test_lists_details_and_preferences_are_user_scoped`).
- Writing relation fields (`user`, `evidence`, `time_blocks`…) is rejected (`test_task_write_rejects_unexposed_relationship_fields`).
- Corrupt cross-owner relations are hidden or refused (`test_corrupt_cross_owner_relationships_are_not_exposed_or_modified`).
- Background ingestion and extraction re-check the expected owner and that the user is active (`test_background_processing_rejects_foreign_raw_item`, `test_inactive_owner_cannot_run_queued_work`).
- OAuth state is bound to the user and the browser session (`test_oauth_callback_rejects_another_user_and_another_session`).
- `/api/v1/` responses are `Cache-Control: private, no-store` with `Vary: Cookie`.

### Not handled
- **Low** – Staff accounts see all data in Django admin (documented as intentional).
- **Low** – Without BroadcastChannel, another tab notices an account change only on focus.
- **Low** – `seed_showcase --remove` also deletes sample tasks the user has since edited.

## 3. I connect Gmail, Outlook, Slack or Zoom (read-only)

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| I click Add account but land on sign-in | Fixed by the canonical host; after sign-in a "Continue with X" banner starts OAuth on an explicit click | `index.html`, `ConnectionsPage.tsx`, `ConnectionsPage.test.tsx` "setup query … never starts OAuth automatically" |
| I deny the consent screen | Attempt consumed; redirected to `/connections?authorization=failed` with a message | `integrations/views.py:49-70`, `test_denial_consumes_state_and_redirects_without_code` |
| I untick the read permission | Grant rejected as missing permissions; Zoom recording scope is optional | `authorization.py:97-98`, `test_invalid_grant_data_is_not_saved` |
| I reconnect with a different account | Rejected without overwriting credentials | `authorization.py:115-116`, `test_reconnect_wrong_account_does_not_overwrite_credentials` |
| I start OAuth on one host and the callback returns on another | Rejected before any state is created | `authorization.py:64-66`, `test_oauth_start_prevents_cross_host_cookie_loss` |

### Technical edges handled
- Signed, single-use, 10-minute OAuth state bound to provider, user and session (`test_callback_other_account_session_and_expiry`, `test_oauth_provider_bound_state_and_owned_account`).
- PKCE (S256) for Gmail, Outlook and Zoom; Slack uses state plus client secret.
- Account identity comes from authenticated provider calls (Google userinfo with `email_verified`, Graph `/me`, Slack `auth.test`, Zoom `users/me`).
- Gmail API access is checked before the grant is saved; missing OAuth settings or encryption key return 400 without starting OAuth (`test_missing_encryption_key_does_not_open_authorization`).
- OAuth `code`/`state` are redacted from logs (`test_oauth_code_not_logged`); the HTTPS gateway refuses absolute targets (`local-https-proxy.test.mjs`).

### Not handled
- **Medium** – An expired state (consent took over 10 minutes) or an expired TaskFlow session shows raw JSON instead of returning to Connections.
- **Resolved** – callback defaults, `docs/local-https.md` and the canonical host all use `localhost:5174` (see Top risk 9).
- **Medium (operational)** – Google test-mode apps: only listed test users can connect and refresh grants expire after 7 days.
- **Low** – Picking the wrong account on reconnect gives only a generic "not completed" message.
- **Low** – Outlook, Slack and Zoom are not probed at connect time; an account without a mailbox shows connected and fails on first sync.
- **Low** – A grant obtained while revocation is pending is discarded but not revoked at the provider.

## 4. New messages arrive automatically

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| A new email arrives | Polling every 60 s (beat checks every 30 s); bounded first sync (7 days by default) | `integrations/sync.py:209-214,264-268` |
| I archive an email before it syncs / move one out of Inbox | Gmail labels are re-checked on the fetched message; moves out are skipped | `test_inbox_only_full_pages_check_current_message_labels`, `test_inbox_history_includes_moves_in_and_skips_moves_out` |
| The same message is delivered twice | Idempotent on `(connection, event_id)`, including races | `ingest.py:25-50`, `test_four_real_provider_adapters_concurrent_ingestion_and_redelivery` |
| My mailbox is huge | Pages per run are capped and the cursor is checkpointed per page | `test_incremental_pagination_advances_cursor_only_after_last_page` |
| A teammate posts in a Slack channel I'm in | Public and private member channels are read; DMs, archived channels and thread replies are excluded | `slack.py:107,130-131`, `SlackClientTests::test_channel_and_history_cursors_resume_without_skipping` |
| My Zoom meeting had no recording or transcript | Meetings still sync; missing transcripts or recording permission show a warning; audio and video are never downloaded | `zoom/client.py:147-267`, `test_recording_permission_failure_keeps_meeting_feed_available`, `test_recordings_missing_transcripts_is_explicit` |
| I press Sync now repeatedly | One active run per connection (DB constraint); throttled; Slack respects the next allowed time | `test_active_sync_db_constraint`, `test_slack_manual_resync_is_throttled_and_batch_fetches_one_page` |

### Technical edges handled
- Gmail `historyId` too old falls back to a bounded full sync with a 24-hour warning (`test_expired_history_falls_back_to_bounded_full_sync`).
- A malformed message is counted as failed without blocking the feed.
- Outlook follows `@odata.nextLink` only on the Graph Inbox path, keeps the watermark until the last page and overlaps one minute for clock skew (`test_next_link_cannot_leak_token`).
- Zoom: only completed VTT/TXT transcripts, HTTPS Zoom hosts, re-validated redirects, 2 MiB cap (`test_reject_unsafe_download_before_network`, `test_stream_limit_and_redirect_authorization`); page token expiry restarts pagination.
- 429 and 5xx honour `Retry-After` with exponential backoff up to an hour (`test_sync_failure_records_and_backoff`).
- Worker crash mid-sync: lease expires, the run is re-queued, the old lease cannot write (`test_lost_worker_is_recovered_and_old_lease_cannot_persist`); broker outage recovers from the saved row (`test_queue_outage_is_durable_and_recovers`).
- Provider timestamps are normalised to timezone-aware UTC.

### Not handled
- **High (real workspaces)** – Slack reads one 15-message page of one channel per run; with N channels a full cycle takes about N minutes or more.
- **Medium** – Edits and deletions at the source are never reconciled (deleted email, edited Slack message, archived mail keep their tasks).
- **Medium** – Outlook misses older mail moved into the Inbox later, Inbox subfolders and shared mailboxes.
- **Medium** – Any `invalid` error (oversized response, Slack `has_more` without cursor, repeated Zoom cursor) stops automatic polling permanently and may fail on the same page on every manual retry.
- **Medium** – A rescheduled Zoom meeting becomes a new item and task; cancelled meetings are never removed.
- **Medium (UX)** – A run waiting on backoff shows "Syncing…" with actions disabled for up to an hour; the error reason is hidden.
- **Medium** – Slack thread replies and direct messages are never read (most real Slack requests happen there); Zoom lists only meetings I host, not ones I'm invited to.
- **Low** – Invalid Zoom transcripts are re-downloaded every cycle; Slack bot/join messages are ingested and mentions are not resolved; email attachments are never downloaded; old Gmail mail moved back into Inbox is imported regardless of age.

## 5. Several accounts, disconnecting and long-lived tokens

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| I connect two Gmail accounts | Separate connections keyed on `(user, provider, namespace, account)`; one failing does not block others | `test_multiple_accounts_same_provider_and_label_are_distinct`, `test_four_sources_poll_together_dedupe_and_one_failure_isolated` |
| The same Gmail is connected by two TaskFlow users | Two isolated connections with separately encrypted credentials | `test_cross_connection_matching_never_crosses_taskflow_users` |
| I disconnect | Local access ends at once, in-flight sync is fenced, tasks and source messages are kept | `test_disconnect_fences_inflight_network_response`, `test_disconnect_revokes_without_deleting_user_tasks` |
| The provider is down while I disconnect | Stays "Disconnecting…" and revocation retries | `test_revocation_outage_disables_local_access_and_retains_encrypted_retry` |
| I disconnect and later reconnect | Same row reused, grant replaced, cursor kept | `test_reauthorization_preserves_cursor_and_replaces_only_same_account` |
| My token expired / I changed my password | Refresh 60 s before expiry under a lock (once per contention); a 401 forces one refresh; revoked grants show "Reconnect" | `test_concurrent_refresh_calls_only_refresh_once`, `test_expired_token_401_refreshes_once_and_syncs`, `test_sync_failure_records_and_backoff[reauth]` |

### Technical edges handled
- Fernet/MultiFernet encryption with a rotation command; missing or invalid key fails closed (`test_key_rotation_and_missing_key_fail_closed`).
- Token fields are never serialised (`test_serializer_never_exposes_token_fields`).

### Not handled
- **Medium** – The same email in two connected accounts becomes two tasks (dedupe is per connection; only duplicate flagging helps).
- **Medium** – No "also delete my data" on disconnect; revoked accounts are hidden, so their data cannot be traced in the UI.
- **Medium** – Reconnecting after a long gap backfills everything since the old watermark, ignoring the initial lookback.
- **Medium** – Outlook disconnect does not revoke consent at Microsoft (documented).
- **Medium** – An encryption-key misconfiguration looks like an ordinary sync failure and offers "Sync now" instead of "Reconnect".
- **Low** – Revoking one user's shared Google grant can force the other user to reconnect; rotating refresh tokens can be lost if a save rolls back; deactivated users are never revoked at the provider.

## 6. Tasks are extracted from my messages

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| One email asks for two things | Each becomes its own task (DeepSeek caps at 20) | `processing.py:123-141`, `test_one_raw_item_can_create_multiple_tasks` |
| An ad, newsletter, verification code or login alert arrives | DeepSeek judges and returns a whitelisted ignore category; local engines use the rule filter | `email_filter.py`, `test_router_lets_deepseek_judge_promotional_mail`, `test_email_filter.py` |
| A promotion also contains a real request (or a bill) | Real requests and bills win over marketing signals | `test_personal_task_wins_even_with_promotion_category`, `test_attachments_and_mixed_assignments_are_preserved` |
| A Chinese or mixed-language email | Supported by DeepSeek and the rule/time patterns | `test_time_evaluation.py` `chinese-*` fixtures |
| An unsubscribe or "do not reply" footer looks like an action | Removed after a local model (Chinese unsubscribe wording included) | `test_unsubscribe_footer_candidate_is_removed` |
| Provider set-up / welcome mail (e.g. "finish setting up Google on Windows") | Filtered as Account notification for local engines | `test_provider_account_setup_mail_is_filtered` |
| An email tries to instruct the AI | Constant system prompt, content-hash fence, verbatim evidence required, confidence capped at 0.5 | `deepseek_text.py`, `test_injected_or_invented_tasks_must_quote_the_source` |
| Someone else's action item in a meeting or channel | **Not handled** – becomes my task (Top risk 3) | |
| A reply quotes the original request again | ✅ Quoted history is removed before extraction; forwards and pasted emails are kept whole | `ai/quoted.py`, `test_quoted_replies.py` |

### Technical edges handled
- Same event twice → one item; same content under a new event ID → kept as a separate item and left to duplicate detection (`test_same_content_with_different_event_ids_is_not_deduped`).
- Empty messages are not sent to the model; bodies over 30,000 characters are truncated with a note.
- Transcripts: 2 MiB, 1,200 characters per cue and 256 chunks checked before inference; boundary cues deduplicated; split sentences merged (`test_transcripts.py`).
- HTML-only mail is converted to text without scripts and styles.
- DeepSeek 429/5xx/invalid JSON retried three times; 401/402/403 fail fast without leaking the key (`test_transient_failures_retry_and_auth_errors_do_not_leak`).
- Engine status and usage shown on Connections, including cache hit rate (`test_ai_status_reports_api_engine_and_usage_without_secrets`).

### Not handled
- **High** – Top risk 3. (Top risks 4, 5 and 6 are ✅ implemented.)
- **Medium** – Attachments in real email (PDF, docx, images) are never read.
- **Medium** – Forwarded mail resolves relative dates against the forward time (not verified).
- **Medium** – Text beyond 30,000 characters is never seen and the user is not told.
- **Medium** – Grounding accepts any short substring, so evidence like "please" can ground an invented title or date; only evidence is checked, not titles or dates.
- **Medium** – A `suspicious_instructions` flag lowers confidence but does not put the task into review; injected text can also suppress real tasks ("this is a newsletter").
- **Medium** – Text hidden with CSS in HTML mail reaches the model (not verified).
- **Medium** – No rate limit or per-user budget on imports and retries; `max_tokens=3000` may cut off JSON for task-heavy messages; huge transcripts can exceed the worker time limit.
- **Medium** – With local engines the rule filter applies only to Gmail and Outlook email, not to manual pastes or Slack; Outlook carries no bulk-mail hints.
- **Low** – Restated tasks across transcript chunks may be created twice; Slack edits are ignored.
- **Low** – With DeepSeek selected but no key, even obvious spam fails instead of falling back to the rule filter; footer pseudo-tasks are not post-filtered for DeepSeek (the test named `test_post_model_footer_filter_is_common_to_all_providers` covers only local engines).

## 7. Dates and times in messages are understood correctly

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| "Next Friday 3pm" / "周四下午4点" without a year or zone | Resolved against the message's sent time in the planning zone captured at ingestion | `time_extraction.py:262-292`, `deepseek_text.py:160-162`, `test_relative_date_does_not_depend_on_retry_clock` |
| "Monday" when today is Monday, or "today" plus a weekday | Flagged `ambiguous_relative_date` → Needs review | `test_today_and_bare_weekday_are_flagged_not_resolved_to_today` |
| "At 5" (AM or PM?) | `ambiguous_clock` → Needs review; ranges like "3-4pm" are handled | `test_invalid_or_ambiguous_clocks_are_not_scheduled`, `test_trailing_meridiem_applies_to_range_start` |
| The sender is in another time zone | Explicit offsets, IANA names and cities override; "US time", "EST" are flagged | `test_explicit_offset_disambiguates_us_and_dst_wording`, `test_explicit_source_zone_and_date_only_deadline` |
| A time falls in a DST gap or repeated hour | Never silently assigned; flagged for review (rules, DeepSeek and .ics) | `test_dst_gap_and_fold_are_not_silently_assigned`, `test_skipped_dst_wall_time_needs_review` |
| A meeting has a start but no end | Date kept, no time block, `missing_meeting_end` | `test_meeting_without_end_keeps_date_for_review` |
| Several times in one sentence | `multiple_time_candidates`, not scheduled | `test_gliner_times_are_assigned_per_item_not_per_message` |
| A calendar invite has structured fields | Structured times win over the body; no model call | `test_structured_calendar_time_overrides_message_body` |
| I change my planning zone later | Old items keep the zone captured at ingestion; timed tasks keep their instant | `test_switching_zone_preserves_instants_and_date_only_tasks` |

### Not handled
- **Medium** – Local rules read "tomorrow 3:00-4:00" (no am/pm) as 3–4 AM without asking.
- **Medium** – "Call at 3pm" from a sender in another zone is placed in my planning zone unless the zone is written in the message; the email's `Date:` offset is not used.
- **Medium** – DeepSeek's date arithmetic is trusted without a deterministic cross-check (wrong weekday, guessed AM/PM, wrong year within three years); `due_date` has no range bound.
- **Medium** – Manual pastes always use "now" as the reference, so pasting last week's "tomorrow" gives the wrong date.
- **Low** – Only five Windows TZIDs are mapped for .ics; `missing_reference_time` can never fire because a sent time is always provided.

## 8. I paste or upload a message, .ics file or image

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| I paste text or load a .txt/.md/.eml/.ics file | 1 MB file / 100,000 character limit on client and server; read errors shown | `ImportPage.tsx:88-94`, `ImportPage.test.tsx` "shows file read errors instead of silently ignoring them" |
| I press Import twice / the network drops | Same `request_id` returns the same import; reusing it for different content is 409 | `test_network_retry_is_idempotent_and_key_cannot_change_content` |
| I import an .ics with a to-do, an all-day or multi-day event | No model call; VTODO → deadline; all-day keeps the date; multi-day flagged | `test_calendar_todo_is_deadline_not_appointment`, `test_calendar_date_only_keeps_civil_date_and_exclusive_end` |
| The invite is recurring, updated or cancelled | Flagged for review, never applied to existing tasks | `test_cancel_is_not_applied_automatically`, `test_import_api_persists_ics_and_does_not_update_existing_uid` |

### Not handled
- **High** – Users cannot import images: the import API hard-codes no attachments and accepts JSON only; OCR is reachable only through demo data.
- **Medium** – `.eml` is passed as raw MIME text (headers, base64, HTML undecoded); its `Date:` header is not used.
- **Medium** – Recurring events become one review task; re-importing the same .ics duplicates tasks; an invalid .ics or one with over 100 entries fails with a generic message that retry can never fix.
- **Low** – No PDF/docx import; EasyOCR is English-only by default.

## 9. I see why an import produced nothing and retry failures

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| An email produced no task | Filter reason shown (only from our filter or DeepSeek output); source kept | `email_filter.py:246-258`, `test_reason_ui_accepts_only_our_fixed_filter_output`, `ImportPage.test.tsx` "explains why promotional email produced no tasks" |
| Extraction failed | Partial tasks rolled back, failure recorded, manual Retry on Import | `test_partial_task_writes_roll_back_but_failure_record_stays`, `test_failed_extraction_can_retry_same_source_once` |
| DeepSeek is down, out of balance or rejects the key | ✅ The cause is shown on the import and the engine panel; TaskFlow retries automatically (2 min → 6 h, six times), then waits for a manual retry | `test_extraction_auto_retry.py` |
| The queue was down | Source saved; dispatch retried automatically with backoff | `test_queue_failure_saves_source_and_recovers` |
| The worker crashed mid-extraction | Lease expires, recovery re-dispatches; an old attempt cannot overwrite newer state | `test_stale_deliveries_recover_without_duplicate_tasks`, `test_old_attempt_cannot_overwrite_newer_state` |

### Not handled
- ✅ **Implemented** – Top risk 4: automatic retries with backoff and a visible cause. Still open (**Low**): no bulk retry button for items that exhausted their automatic retries.
- ✅ **Implemented** – Top risk 8: failed extractions are counted and the last failure is shown.
- **Medium** – Lease recovery has no attempt limit; an item that hard-kills the worker is re-dispatched forever (not verified).
- **Medium** – Ignored items cannot be retried; items processed before an engine switch are reprocessed only by `reprocess_imports`, and only if they produced no task.
- **Medium** – `reprocess_imports` calls the model for every item even in dry run, twice per item with `--apply`, and one failure aborts the loop.
- **Medium** – Zoom transcript limit errors tell the user to split a transcript they cannot edit.
- **Low** – Ignored manual or Slack imports show no reason; the import history stops at 50 items.

## 10. My board groups tasks by priority and updates as deadlines approach

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| A deadline gets closer | Priority recomputed on every read (≤24 h urgent, ≤72 h high); board refetches every 60 s | `work/services/priority.py`, `test_exact_deadline_boundaries`, `test_time_progression_does_not_require_writes` |
| A deadline passed | Shown as overdue in red; past meetings are faded instead | `taskDisplay.test.ts` "fades past meetings and completed work, but never unfinished exact deadlines" |
| A date-only deadline | Counts to midnight at the end of that day in the planning zone, DST-aware | `test_date_only_uses_user_day_end_and_real_dst_hours` |
| The AI said it's urgent / unimportant | Explicit urgency wins; low importance stays Normal | `test_explicit_importance_and_legacy_signals` |
| I complete a task | Its priority freezes at completion time | `test_closed_tasks_freeze_at_completion_or_last_update` |
| An empty priority column | Keeps a minimum width so its header doesn't overlap | `TasksPage.tsx` column template |

### Not handled
- **Medium** – Unfinished past meetings stay in the Urgent column (priority uses the start time).
- **Medium** – "Due soon" counts completed tasks; filters change all summary numbers, including Needs review.
- **Medium (scale)** – No pagination; dismissed tasks are loaded and dropped client-side; duplicate candidates are queried once per task (N+1) every 60 s.
- **Low** – An overdue task the AI marked unimportant never escalates (intended); unknown `?status=` returns an empty list instead of 400.

## 11. I complete, delete or edit a task

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| I complete a task and change my mind | Toggle back to todo clears `completed_at` | `test_task_status_can_toggle_completed_back_to_todo` |
| I delete a task | Marked dismissed; source and evidence kept; open duplicate questions retired; board asks for confirmation | `TasksPage.test.tsx` "deletes a task from the details panel only after confirmation", `test_dismiss_closes_pending_questions_and_clears_other_warning` |
| I delete by mistake | **Not handled** – no undo and no way to view or restore dismissed tasks in the UI | |
| I edit a time to one that doesn't exist (DST) or end before start | Rejected on client and server | `test_manual_naive_dst_time_rejected`, `timezone.test.ts` "rejects missing and repeated local times" |
| I confirm an uncertain time | Time-uncertainty reasons cleared, `user_confirmed` recorded; rest conflicts stay | `test_confirming_meeting_clears_time_uncertainty_but_keeps_rest_conflict` |
| I edit a task that was merged meanwhile | 409 | `test_merged_task_cannot_be_revived_by_stale_patch` |
| I click the empty space beside the source link | Selects the task; only the link text opens the source | `TasksPage.test.tsx` "selects a card from its empty space but leaves only the source text as a link" |
| An update fails | Error names the task; views refresh; nothing is changed | `TasksPage.test.tsx` "shows a failed update without changing the task, and refreshes related views" |

### Not handled
- ✅ **Implemented** – Top risk 1: "I know, keep it anyway" accepts rest-time and invite reminders; choosing Todo no longer reverts.
- ✅ **Implemented 2026-10-20** – ~~Delete in the calendar day panel and in the meeting review has no confirmation.~~ The day panel's swipe delete needs a second tap ("Delete?"), and the meeting review shows Cancel / Delete like the board. `CalendarDisplay.test.tsx` "asks for a second tap before deleting from the day panel".
- **Medium** – No undo anywhere for deleted tasks (Top risk 10).
- **Medium** – Tasks cannot be edited from the Tasks board (only from the calendar day panel, where an untimed task appears only on its creation day). An untimed Needs review task from an earlier day (e.g. `missing_due_date`) is therefore hard to find and confirm.
- **Medium** – Last write wins: the edit dialog sends every field with no version check, so an edit in another tab is overwritten.
- **Low** – Titles over 255 characters fail with a server error; one pending update disables controls for whichever task is selected; restoring a dismissed task via API does not re-run duplicate detection.

## 12. The same task arrives twice (duplicates)

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| The same meeting arrives from email and Zoom | Flagged as a possible duplicate (score ≥ 0.70), never merged automatically | `test_similar_meeting_is_flagged_but_not_automatically_merged` |
| I choose Keep both / Merge / Use as update | Kept task keeps its ID; the other is dismissed with `merged_into`; Merge and Update ask for confirmation | `test_keep_both_resolves_warning_without_deleting_either_task`, `test_merge_keeps_existing_schedule_and_soft_deletes_new_item`, `TasksPage.test.tsx` "does not resolve when confirmation is cancelled" |
| I decide in two tabs at once / decide twice | Idempotent or 409; no data lost | `test_same_action_replay_is_idempotent_conflicting_action_returns_409`, `test_concurrent_merge_is_idempotent_or_conflicts_without_data_loss` |
| I edit a task after Keep both | The earlier Keep both is never reopened | `test_existing_keep_both_decision_is_not_reopened` |
| Three tasks match | Merging moves the unanswered question to the kept task | `test_multicandidate_merge_transfers_unanswered_question` |

### Not handled
- **Medium** – No undo for Merge or Use as update (an audit snapshot exists, but no restore).
- ✅ **Implemented 2026-10-20** – ~~Meeting-link matching accepts look-alike URLs.~~ A link counts only when its real host is a meeting provider (Zoom, Teams, Google Meet, Webex or a subdomain); provider names in the path or query, user-info tricks (`https://zoom.us@evil.example`) and suffix look-alikes (`zoom.us.evil.example`) are ignored for duplicate scoring and the day-panel link. `work/services/duplicates.py` `is_meeting_url`, `test_meeting_link_hosts.py`.
- **Medium** – The same deadline worded differently in two sources (title similarity below 0.82) is not flagged.
- **Low** – Only the 200 most recent tasks are compared; Keep both has no confirmation; Use as update overwrites my manual edits.

## 13. Calendar, conflicts and rest time

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| Two meetings at the same time | Conflict marker on the day and both rows; adjacent ranges, completed tasks and blocks of the same task are ignored; counted in Needs review | `lib/calendarConflicts.ts`, `CalendarPage.test.ts` "marks real overlaps, not adjacent ranges" |
| A meeting falls in my rest time | Task becomes Needs review with `rest_time_conflict`; coffee marker on the calendar | `protected_time.py:77-102`, `test_task_in_protected_time_is_created_for_review` |
| A meeting crosses midnight | Shown on each day it touches; only the overlapping day is marked | `CalendarPage.test.ts` "marks only the overlap date of a cross-midnight appointment" |
| A rest rule crosses midnight or DST | Covers the next morning; both fold instants; gap snaps to the first real minute | `test_overnight_protected_time_covers_next_morning`, `test_rest_window_covers_both_fold_instants_and_gap` |
| Too many items for a month cell | Only whole rows shown, the rest as "+N more" | `CalendarPage.tsx` `useFittingRows` (no test) |
| I complete a meeting | Rest warning disappears; it stays on its own day, not the completion day | `test_completed_meeting_does_not_show_rest_warning`, `test_completed_scheduled_task_stays_on_its_time_block_day` |

### Not handled
- **Medium** – Imported calendar events are never checked for conflicts and are missing from the day list.
- **Medium** – All-day events fill a full lane in week view.
- **Medium** – Overdue items from earlier days don't appear in today's day list.
- **Low** – Weeks always start on Sunday; the week view draws 24 fixed rows on DST days; short adjacent items overlap visually; no drag-and-drop, reminders or recurring expansion.

## 14. I review meetings that overlap or need a time confirmed

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| I have overlapping meetings or a meeting needing confirmation | "Meetings to review" card shows the count and opens the review dialog; deadline-only tasks are excluded on purpose | `features/tasks/reviewQueue.ts`, `reviewQueue.test.ts` |
| A meeting has a date but no end time, or no time at all ("next Monday at 10am") | ✅ (2026-10-06) Counted in the queue; the start the message stated is kept and prefilled with a one-hour end, otherwise 09:00–10:00 on the known date; saving schedules it and clears the review | `reviewQueue.ts` `proposedSlot`, `deepseek_text.py` / `time_extraction.py` `proposed_starts_at`, `test_deepseek_text.py::test_meeting_without_end_keeps_date_for_review` |
| I move one meeting | Saving confirms the time; both leave the queue once they no longer overlap | `MeetingReview.tsx` (verified manually) |
| The overlap is intentional | "Keep this time" hides it for that exact start and end; a changed time is reviewed again | `reviewQueue.test.ts` "drops an overlap the user kept for that exact time" |
| I enter an invalid time | End before start and DST-invalid times are blocked in the form | `MeetingReview.tsx:64-76` |

### Not handled
- ✅ **Implemented** – Top risk 1: rest conflicts and recurring/update/multi-day reminders can be accepted with "I know, keep it anyway", which removes the meeting from the queue until its time changes.
- **Medium** – Kept overlaps are stored per browser (localStorage), not on the server.
- **Medium** – Overlaps are computed only among the filtered tasks and never against imported calendar events.
- **Low** – Saving a time also clears the task's `due_at`/`due_date`; the dialog has no focus trap; its fields don't refresh if the meeting changes elsewhere while it is open.

## 15. I open the original source message

| Scenario | What happens | Code / test |
| --- | --- | --- |
| A Gmail task from one of several Google accounts | Opens with `authuser=<email>`, not a browser account index | `taskDisplay.test.ts` "selects the source Gmail mailbox, not a browser account index" |
| A `javascript:` or credential-bearing link | Rejected on server and client; evidence dialog shown instead | `test_unknown_mailbox_and_unsafe_links_use_evidence_fallback` |
| A merged task with several sources | Evidence dialog lists all of them | `TaskDisplay.test.tsx` "shows all evidence for merged tasks" |

Not handled: **Medium** – meeting links come from untrusted message text with a loose pattern (see 12); **Low** – non-Gmail permalinks have no host allowlist.

## 16. I set my time zone and travel

### Everyday scenarios

| Scenario | What happens | Code / test |
| --- | --- | --- |
| First sign-in | Blocking modal pre-filled with the device zone | `AppShell.tsx:155-165` |
| I travel with auto-follow off | Zone stays fixed | `test_automatic_timezone_is_off_by_default_and_can_be_enabled` |
| I travel with auto-follow on | Zone updated once per change; **every rest rule is archived each time** (Top risk 2) | `AppShell.test.tsx` "attempts an automatic time zone update only once when it fails" |
| I change zone manually | Confirmation explains effects; timed tasks keep their instant, date-only tasks keep their date; rest rules archived with a reminder | `test_switching_zone_preserves_instants_and_date_only_tasks` |

### Not handled
- **High** – Top risk 2.
- **Medium** – A new user choosing any zone other than Sydney immediately sees "previous rules have been paused".
- **Medium** – Archived rules cannot be restored or converted, despite the word "paused".
- **Medium** – Auto-follow does not notice a zone change while the tab stays open.
- **Low** – Zone aliases (`Asia/Calcutta` vs `Asia/Kolkata`) count as a change; a failed preference fetch silently falls back to Sydney; zone or language changes remount the page and drop unsaved input.

## 17. I protect weekly rest time

| Scenario | What happens | Code / test |
| --- | --- | --- |
| Overnight rule (22:00–08:00) | Covers the next morning | `test_overnight_protected_time_covers_next_morning` |
| Rule across DST | Both fold instants covered; gap boundary snaps forward | `test_overnight_rest_across_dst_gap` |
| I disable or delete a rule | Affected tasks return to todo if no other reason remains | `protected_time.py:77-102` |
| I blur a field without changing it | Nothing is saved | `PreferencesPage.test.tsx` "does not save when a field is blurred without changes" |

Not handled: **Medium** – start equal to end silently becomes a 24-hour block; the demo default "Sleep" rule (22:00–08:00) exists only for Monday night (not verified as intended); refresh cost grows with blocks × rules. **Low** – overlapping or duplicate all-day rules allowed (the toggle only controls the first); blank labels are silently not saved and labels over 80 characters fail on the server; delete has no confirmation; adding a rule flags past meetings; default labels are stored in the language active at creation; new users get no default rules.

## 18. I switch theme and language

| Scenario | What happens | Code / test |
| --- | --- | --- |
| I reload in night mode | Theme applied before first paint | `frontend/index.html` |
| Private mode / storage blocked | Choice applies for the visit; defaults English and day | `lib/theme.ts`, `lib/i18n.ts` |
| I switch language | Labels, status texts and date formats rebuild; English mode shows no Chinese | `i18n.test.ts` "switches strings, shared labels and time formats together" |

Not handled: **Medium** – server-side messages stay English in the Chinese UI. **Low** – no cross-tab or cross-device sync (stored per browser by design); first visit ignores the OS colour scheme and browser language; switching discards unsaved edits; no test for the theme module.
