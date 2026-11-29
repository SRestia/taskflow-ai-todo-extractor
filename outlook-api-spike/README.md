# Outlook API Spike

Standalone test app for validating Microsoft identity platform OAuth and read-only Outlook/Microsoft Calendar access through Microsoft Graph.

## Setup

1. Open **Microsoft Entra admin center → App registrations → New registration**.
2. Choose an account type appropriate for the test. Use “Accounts in any organizational directory and personal Microsoft accounts” if you need both work/school and personal accounts.
3. Add a **Web** redirect URI:

```text
http://localhost:5052/auth/microsoft/callback
```

4. Under **API permissions → Microsoft Graph → Delegated permissions**, add:

```text
User.Read
Mail.Read
Calendars.Read
```

The app also requests the standard OpenID Connect scopes `openid profile offline_access` in the OAuth URL; these are not additional Graph data permissions.

`Mail.Read` is used because the spike displays message body text. Your university tenant may require an administrator to grant consent, depending on tenant policy.

5. Under **Certificates & secrets**, create a client secret and copy its value immediately.
6. Copy `.env.example` to `.env` and fill `MICROSOFT_CLIENT_ID` and `MICROSOFT_CLIENT_SECRET`.
7. Install and run:

```powershell
npm install
npm start
```

Open <http://localhost:5052> and click **Connect Microsoft**.

The app uses Microsoft's official `@azure/msal-node` library. The MSAL token cache and account metadata live only in the local server session. It is intentionally separate from the main TaskFlow Django app and does not persist provider secrets or raw Microsoft Graph payloads.

## Notes

- The authorization endpoint is Microsoft's `/oauth2/v2.0/authorize` flow for the configured tenant (`common` by default).
- The page reads `/me/messages` and `/me/calendarView` from Microsoft Graph.
- Redirect URI matching is exact. If you change the port or path, change both `.env` and the Entra app registration.
