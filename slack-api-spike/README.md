# Slack API Spike

Standalone test app for validating Slack OAuth v2 installation and read-only Slack Web API access.

## Setup

1. Create a Slack app at <https://api.slack.com/apps>.
2. Under **OAuth & Permissions**, add this redirect URL:

```text
https://localhost:5051/auth/slack/callback
```

Slack requires OAuth redirect URLs to use HTTPS. On Windows, install `mkcert`, trust its local CA, and create a local certificate:

```powershell
winget install FiloSottile.mkcert
mkcert -install
New-Item -ItemType Directory -Force certs
mkcert -key-file certs/localhost-key.pem -cert-file certs/localhost.pem localhost 127.0.0.1 ::1
```

If `winget` is unavailable, install `mkcert` from <https://github.com/FiloSottile/mkcert> and run the same `mkcert` commands.

3. Under **OAuth & Permissions → Scopes → Bot Token Scopes**, add:

```text
channels:read
channels:history
channels:join
groups:read
groups:history
im:read
im:history
mpim:read
mpim:history
users:read
```

4. Copy the app's **Client ID** and **Client Secret** into `.env`:

```powershell
Copy-Item .env.example .env
```

5. Install and run:

```powershell
npm install
npm start
```

Open <https://localhost:5051> and click **Install Slack app**. Accept the browser's local certificate if prompted. After installation, the spike automatically joins public channels before reading their history. Private channels still require the bot to be explicitly added.

The app keeps the Slack access token in the local server session only. It is intentionally separate from the main TaskFlow Django app and does not persist provider secrets or raw Slack payloads.

## Notes

- Slack uses the official OAuth v2 flow at `slack.com/oauth/v2/authorize` and exchanges the code at `slack.com/api/oauth.v2.access`.
- The page lists conversations and reads a small number of recent messages through Slack Web API.
- Slack's redirect URL must match the URL configured in the app. For a deployed app, use HTTPS with a trusted certificate.
