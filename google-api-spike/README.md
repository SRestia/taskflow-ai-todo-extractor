# Google API Spike

Standalone test app for validating Google OAuth, Gmail read, and Google Calendar read logic.

## Setup

1. Create an OAuth Client ID in Google Cloud Console.
2. Enable Gmail API and Google Calendar API for the same project.
3. Add this authorized redirect URI:

```text
http://localhost:5050/auth/google/callback
```

4. Copy `.env.example` to `.env` and fill:

```text
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
SESSION_SECRET=
```

## Run

```powershell
cd google-api-spike
npm install
npm start
```

Open:

```text
http://localhost:5050
```

The app keeps Google tokens in the local server session only. It is intentionally rough and separate from the main TaskFlow app.

## Notes

- `access_type=offline` requests a refresh token.
- `prompt=consent` is used so the test app reliably gets a refresh token during repeated local tests.
- The page fetches Gmail messages and calendar events up to the configured local limits.
- For production, tokens should be encrypted at rest and synced through the existing `EventEnvelope` pipeline instead of displayed directly.
