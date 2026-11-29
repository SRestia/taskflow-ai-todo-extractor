import "dotenv/config";

import crypto from "node:crypto";
import express from "express";
import session from "express-session";
import { ConfidentialClientApplication } from "@azure/msal-node";

const app = express();
const port = Number(process.env.PORT || 5052);
const graphScopes = ["openid", "profile", "offline_access", "User.Read", "Mail.Read", "Calendars.Read"];

app.use(
  session({
    name: "outlook-api-spike.sid",
    secret: process.env.SESSION_SECRET || "dev-outlook-api-spike-secret",
    resave: false,
    saveUninitialized: false,
    cookie: { httpOnly: true, sameSite: "lax", secure: false },
  }),
);
app.use(express.static("public"));

app.get("/auth/microsoft", async (req, res, next) => {
  try {
    if (!isConfigured()) {
      return res.status(500).send("Missing MICROSOFT_CLIENT_ID or MICROSOFT_CLIENT_SECRET. Copy .env.example to .env first.");
    }

    const state = crypto.randomBytes(24).toString("hex");
    req.session.microsoftOAuthState = state;
    const client = createMsalClient(req);
    const url = await client.getAuthCodeUrl({
      scopes: graphScopes,
      redirectUri: getRedirectUri(),
      state,
      prompt: "select_account",
    });
    return res.redirect(url);
  } catch (error) {
    return next(error);
  }
});

app.get("/auth/microsoft/callback", async (req, res, next) => {
  try {
    const { code, state, error, error_description: errorDescription } = req.query;
    if (error) {
      return res.status(400).send(`Microsoft returned an OAuth error: ${escapeHtml(errorDescription || error)}`);
    }
    if (!code || !state || state !== req.session.microsoftOAuthState) {
      return res.status(400).send("Invalid OAuth callback.");
    }

    const client = createMsalClient(req);
    const result = await client.acquireTokenByCode({
      code: String(code),
      scopes: graphScopes,
      redirectUri: getRedirectUri(),
    });
    if (!result?.account) throw new Error("Microsoft did not return an account.");

    req.session.microsoftAccount = {
      homeAccountId: result.account.homeAccountId,
      username: result.account.username,
      name: result.account.name,
    };
    req.session.microsoftOAuthState = null;
    persistMsalCache(req, client);
    return res.redirect("/");
  } catch (error) {
    return next(error);
  }
});

app.post("/auth/logout", (req, res) => {
  req.session.destroy(() => res.status(204).end());
});

app.get("/api/status", (req, res) => {
  res.json({
    connected: Boolean(req.session.microsoftAccount),
    configured: isConfigured(),
    redirectUri: getRedirectUri(),
    tenant: process.env.MICROSOFT_TENANT_ID || "common",
    scopes: graphScopes,
  });
});

app.get("/api/outlook-data", async (req, res, next) => {
  try {
    const accessToken = await getAccessToken(req);
    const maxMessages = getIntEnv("MAX_MAIL_MESSAGES", 50);
    const maxEvents = getIntEnv("MAX_CALENDAR_EVENTS", 50);
    const startDateTime = new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString();
    const endDateTime = new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString();

    const messageUrl = graphUrl("/me/messages", {
      $top: maxMessages,
      $select: "id,receivedDateTime,subject,from,toRecipients,bodyPreview,body,webLink,isRead",
      $orderby: "receivedDateTime desc",
    });
    const calendarUrl = graphUrl("/me/calendarView", {
      startDateTime,
      endDateTime,
      $top: maxEvents,
      $select: "id,subject,start,end,location,organizer,attendees,webLink,isCancelled",
      $orderby: "start/dateTime",
    });

    const [profile, messages, events] = await Promise.all([
      graphRequest("/me?$select=displayName,mail,userPrincipalName", accessToken),
      graphCollection(messageUrl, accessToken, maxMessages),
      graphCollection(calendarUrl, accessToken, maxEvents),
    ]);

    return res.json({
      profile,
      messages: messages.map(normalizeMessage),
      events: events.map(normalizeEvent),
      window: { startDateTime, endDateTime },
      limits: { maxMessages, maxEvents },
    });
  } catch (error) {
    return next(error);
  }
});

app.use((error, _req, res, _next) => {
  console.error(error);
  res.status(error.statusCode || 500).json({ detail: error.message || "Unexpected server error." });
});

app.listen(port, () => {
  console.log(`Outlook API spike running at http://localhost:${port}`);
  console.log(`OAuth redirect URI: ${getRedirectUri()}`);
});

function isConfigured() {
  return Boolean(process.env.MICROSOFT_CLIENT_ID && process.env.MICROSOFT_CLIENT_SECRET);
}

function getRedirectUri() {
  return process.env.MICROSOFT_REDIRECT_URI || `http://localhost:${port}/auth/microsoft/callback`;
}

function createMsalClient(req) {
  const client = new ConfidentialClientApplication({
    auth: {
      clientId: process.env.MICROSOFT_CLIENT_ID,
      clientSecret: process.env.MICROSOFT_CLIENT_SECRET,
      authority: `https://login.microsoftonline.com/${process.env.MICROSOFT_TENANT_ID || "common"}`,
    },
  });
  if (req.session.msalCache) client.getTokenCache().deserialize(req.session.msalCache);
  return client;
}

async function getAccessToken(req) {
  if (!req.session.microsoftAccount) {
    const error = new Error("Connect Microsoft first.");
    error.statusCode = 401;
    throw error;
  }

  const client = createMsalClient(req);
  const account = await client.getTokenCache().getAccountByHomeId(req.session.microsoftAccount.homeAccountId);
  if (!account) {
    const error = new Error("Microsoft session expired. Connect Microsoft again.");
    error.statusCode = 401;
    throw error;
  }
  const result = await client.acquireTokenSilent({ account, scopes: graphScopes });
  persistMsalCache(req, client);
  return result.accessToken;
}

function persistMsalCache(req, client) {
  req.session.msalCache = client.getTokenCache().serialize();
}

function graphUrl(path, params) {
  const url = new URL(`https://graph.microsoft.com/v1.0${path}`);
  url.search = new URLSearchParams(Object.entries(params).map(([key, value]) => [key, String(value)])).toString();
  return url.toString();
}

async function graphRequest(urlOrPath, accessToken) {
  const url = urlOrPath.startsWith("http") ? urlOrPath : `https://graph.microsoft.com/v1.0${urlOrPath}`;
  const response = await fetch(url, {
    headers: { authorization: `Bearer ${accessToken}`, prefer: 'outlook.timezone="UTC"' },
  });
  const data = await response.json();
  if (!response.ok) {
    const message = data.error?.message || response.statusText;
    const error = new Error(`Microsoft Graph failed: ${message}`);
    error.statusCode = response.status;
    throw error;
  }
  return data;
}

async function graphCollection(url, accessToken, maxItems) {
  const items = [];
  let nextUrl = url;
  while (nextUrl && items.length < maxItems) {
    const page = await graphRequest(nextUrl, accessToken);
    items.push(...(page.value || []));
    nextUrl = page["@odata.nextLink"] || null;
  }
  return items.slice(0, maxItems);
}

function normalizeMessage(message) {
  return {
    id: message.id,
    receivedDateTime: message.receivedDateTime,
    subject: message.subject || "(no subject)",
    from: message.from?.emailAddress?.address || "",
    fromName: message.from?.emailAddress?.name || "",
    to: (message.toRecipients || []).map((item) => item.emailAddress?.address).filter(Boolean),
    preview: message.bodyPreview || "",
    body: message.body?.content || "",
    bodyType: message.body?.contentType || "text",
    webLink: message.webLink || "",
    isRead: Boolean(message.isRead),
  };
}

function normalizeEvent(event) {
  return {
    id: event.id,
    subject: event.subject || "(no title)",
    start: event.start?.dateTime || null,
    startTimeZone: event.start?.timeZone || "UTC",
    end: event.end?.dateTime || null,
    endTimeZone: event.end?.timeZone || "UTC",
    location: event.location?.displayName || "",
    organizer: event.organizer?.emailAddress?.address || "",
    attendees: (event.attendees || []).map((item) => item.emailAddress?.address).filter(Boolean),
    webLink: event.webLink || "",
    isCancelled: Boolean(event.isCancelled),
  };
}

function getIntEnv(name, fallback) {
  const value = Number(process.env[name]);
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : fallback;
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}
