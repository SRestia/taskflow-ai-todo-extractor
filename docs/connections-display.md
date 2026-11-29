# Connections platform cards

## Scope

- Six cards appear in order: Gmail, Outlook, Slack, Teams, Zoom, Other email.
  The grid uses one column below 768 px, two below 1280 px, and three at 1280 px
  and above. Cards stretch to equal heights within each row. Single-column
  cards use a smaller minimum height to reduce empty space on phones.
- Real Gmail accounts appear as separated, unframed rows within the Gmail card.
  The green connected badge counts authorized, non-disconnected accounts only,
  not accounts that need reauthorization or pending revocations. Fully revoked
  accounts are hidden.
  Pending provider revocations stay visible with locked actions until complete.
- Add account uses the existing neutral Gmail launcher returned by
  `GET /api/v1/connections/`. It must not use a verified account's OAuth start
  endpoint: reconnecting an existing account rejects a different Google identity.
- Reconnect targets the selected verified account. Sync and Disconnect also
  target only that row's connection ID.
- No OAuth scopes, token handling, database models, polling mode, or backend
  behavior changed in this UI revision.

## Presentation

- Connected: green dot, last sync time, and an icon-only Sync now button.
- Queued, started, or locally requested sync: green dot, received count when
  available, spinning icon, and disabled Syncing action. No invented percentage
  is shown because the API does not supply a total progress denominator.
- Reauthorization required: amber dot and Reconnect. This takes precedence over
  a stale failed/running sync result.
- Authorized sync failure: red dot, reason, and Sync now to retry.
- Pending provider revocation: amber dot, Disconnecting, no mutable actions.
- Partial-sync warning: amber dot with the backend's warning.
- Long mailbox addresses use an ellipsis, with the complete address on hover.
- Successful imported/skipped counts, full failure/warning details, retry times,
  and Disconnect are in the account's ellipsis disclosure. Disconnect still
  requires confirmation and does not delete imports or tasks.
- Relative sync timestamps update each minute. The exact timestamp is available
  on hover, using the saved planning timezone and existing clock/zone helpers.
  Regional abbreviations such as AEDT/AEST are preferred; IANA names replace
  GMT-offset-only labels where no abbreviation is available.
- Internal platform IDs and account namespaces are not rendered.
- Upcoming providers have a Coming soon badge and short description, with no
  account statuses or buttons. The shared PlatformCard shell can be reused when
  another provider is implemented; no other real provider is enabled here.
- Other email has a dashed border and a router link to the existing Import page.
  No feedback link was added because there is no feedback destination configured.
- Mock accounts and their controls are isolated in the initially closed Demo
  sources disclosure. Zoom remains a disabled backend placeholder and has no
  demo action buttons.
- The previous Mode card was redundant: operational mode remains in the API,
  but real versus demo identity is now explicit in the layout.

## Validation

Frontend tests cover account counts, healthy/running/failed/expired states,
per-account actions, pending revocation, empty and revoked-account states,
neutral add-account routing, configuration errors, menu-only sync statistics,
demo isolation, confirmation/cancel, menu dismissal, mailbox ellipsis/hover,
card order, responsive grid classes, Coming soon cards, and the Import link.
Timestamp tests cover relative dates, midnight date conversion, invalid values,
prior-year dates, and Sydney daylight-saving abbreviations.

Visual checks use the same signed-in account and Australia/Sydney timezone for
the before/after captures. Background mailbox polling continues normally, so
the relative last-sync text may update between captures. Separate synthetic
fixtures exercise long addresses and all account states without changing the
development database or making Google requests.

Desktop 1440 px and mobile 390/320 px checks include long mailbox addresses,
all account states, and confirmation dialogs. The shared body minimum width now
respects available width so a vertical scrollbar at 320 px does not introduce
a horizontal scrollbar.

Actual new-account authorization, revocation, and manual mailbox synchronization
are not executed as part of visual QA; the existing API calls are mocked in the
interaction tests. The production bundle still has its existing >500 kB warning.
