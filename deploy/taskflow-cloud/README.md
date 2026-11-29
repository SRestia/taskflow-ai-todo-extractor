# TaskFlow cloud deploy

API engines only (DeepSeek, OpenAI, Claude with each user's own key); no local model or OCR.
Runs in `/opt/taskflow` beside other services, behind the host Caddy, with hard memory and CPU
caps on every container (about 230 MB in use).

## Install or update

Build `taskflow-backend:<version>` from `backend/Dockerfile.cloud`, `docker save | gzip` it to
`/tmp/taskflow-backend.tar.gz`, tar `compose.yml` and `web/` (with the built `frontend/dist`) to
`/tmp/taskflow-bundle.tar.gz`, copy `install.sh`, then on the host:

```bash
bash /tmp/install.sh <version> taskflow.<host-ip-with-dashes>.sslip.io
```

`install.sh` generates the database password, Django secret and token encryption key on the host
the first time (`/opt/taskflow/secrets`, root only), starts the stack and adds one Caddy site.

## Demo data

Eight realistic messages (Gmail, Outlook, Slack, a Zoom transcript; one promotion that should be
ignored, one urgent message in Chinese) can be loaded into a user's demo sources. They run through
the user's own extraction engine, so that user needs an API key saved. Dates are relative to today.

```bash
sudo docker compose -p taskflow exec -T backend python manage.py seed_demo_messages --username <name>
sudo docker compose -p taskflow exec -T backend python manage.py seed_demo_messages --username <name> --remove
```

## Source accounts (OAuth)

One developer app per platform serves every user: users only click **Add account** and sign in.
The client IDs and secrets go in `/opt/taskflow/secrets/taskflow.env` (`GOOGLE_OAUTH_CLIENT_ID`,
`GOOGLE_OAUTH_CLIENT_SECRET`, `MICROSOFT_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_SECRET`,
`MICROSOFT_OAUTH_TENANT_ID`, `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `ZOOM_OAUTH_CLIENT_ID`, and
`ZOOM_OAUTH_CLIENT_SECRET` for a confidential Zoom app; leave the Zoom secret out for a public PKCE app). Each app must also list its cloud callback:

| Platform | Where to add it | Callback URL |
| --- | --- | --- |
| Gmail | Google Cloud Console → APIs & Services → Credentials → the OAuth client → Authorized redirect URIs | `https://<domain>/api/v1/oauth/gmail/callback/` |
| Outlook | Microsoft Entra admin center → App registrations → the app → Authentication → Web → Redirect URIs | `https://<domain>/api/v1/oauth/outlook/callback/` |
| Slack | api.slack.com/apps → the app → OAuth & Permissions → Redirect URLs | `https://<domain>/api/v1/oauth/slack/callback/` |
| Zoom | marketplace.zoom.us → the app → Basic Information → OAuth Redirect URL **and** OAuth Allow List | `https://<domain>/api/v1/oauth/zoom/callback/` |

Keep the existing `127.0.0.1` callbacks so local installs keep working.

Limits for a demo:

- Google: while the app is in **Testing**, only the test users listed on the OAuth consent screen
  (up to 100) can sign in, and Gmail read access is a restricted scope. Opening it to everyone
  requires Google verification, a security assessment and a domain you own (not sslip.io).
- Microsoft: personal accounts work; school or work accounts may need an administrator's consent.
- Slack and Zoom: accounts outside the developer's own workspace or account need the app to be
  distributable (Slack: Manage Distribution; Zoom: the app must allow other accounts).
