import "dotenv/config";

import crypto from "node:crypto";
import express from "express";
import session from "express-session";
import { google } from "googleapis";

const app = express();
const port = Number(process.env.PORT || 5050);

const scopes = [
  "https://www.googleapis.com/auth/gmail.readonly",
  "https://www.googleapis.com/auth/calendar.readonly",
];

app.use(
  session({
    name: "google-api-spike.sid",
    secret: process.env.SESSION_SECRET || "dev-google-api-spike-secret",
    resave: false,
    saveUninitialized: false,
    cookie: {
      httpOnly: true,
      sameSite: "lax",
      secure: false,
    },
  }),
);

app.use(express.static("public"));

app.get("/auth/google", (req, res) => {
  const oauth2Client = createOAuthClient();
  const state = crypto.randomBytes(24).toString("hex");
  req.session.oauthState = state;

  const url = oauth2Client.generateAuthUrl({
    access_type: "offline",
    include_granted_scopes: true,
    prompt: "consent",
    scope: scopes,
    state,
  });

  res.redirect(url);
});

app.get("/auth/google/callback", async (req, res, next) => {
  try {
    const { code, state, error } = req.query;
    if (error) {
      return res.status(400).send(`Google returned an OAuth error: ${error}`);
    }
    if (!code || !state || state !== req.session.oauthState) {
      return res.status(400).send("Invalid OAuth callback.");
    }

    const oauth2Client = createOAuthClient();
    const { tokens } = await oauth2Client.getToken(String(code));
    req.session.tokens = tokens;
    req.session.oauthState = null;

    res.redirect("/");
  } catch (error) {
    next(error);
  }
});

app.post("/auth/logout", (req, res) => {
  req.session.destroy(() => {
    res.status(204).end();
  });
});

app.get("/api/status", (req, res) => {
  res.json({
    connected: Boolean(req.session.tokens),
    configured: Boolean(process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET),
    redirectUri: getRedirectUri(),
    scopes,
  });
});

app.get("/api/google-data", async (req, res, next) => {
  try {
    if (!req.session.tokens) {
      return res.status(401).json({ detail: "Connect Google first." });
    }

    const oauth2Client = createOAuthClient();
    oauth2Client.setCredentials(req.session.tokens);
    oauth2Client.on("tokens", (tokens) => {
      req.session.tokens = { ...req.session.tokens, ...tokens };
    });

    const [gmailMessages, calendars] = await Promise.all([
      fetchGmailMessages(oauth2Client),
      fetchCalendarEvents(oauth2Client),
    ]);

    res.json({
      gmail: gmailMessages,
      calendars,
      limits: {
        maxGmailMessages: getIntEnv("MAX_GMAIL_MESSAGES", 100),
        maxCalendarEventsPerCalendar: getIntEnv("MAX_CALENDAR_EVENTS_PER_CALENDAR", 100),
      },
    });
  } catch (error) {
    next(error);
  }
});

app.use((error, req, res, _next) => {
  console.error(error);
  res.status(500).json({
    detail: error.message || "Unexpected server error.",
    googleError: error.response?.data || null,
  });
});

app.listen(port, () => {
  console.log(`Google API spike running at http://localhost:${port}`);
  console.log(`OAuth redirect URI: ${getRedirectUri()}`);
});

function createOAuthClient() {
  return new google.auth.OAuth2(
    process.env.GOOGLE_CLIENT_ID,
    process.env.GOOGLE_CLIENT_SECRET,
    getRedirectUri(),
  );
}

function getRedirectUri() {
  return process.env.GOOGLE_REDIRECT_URI || `http://localhost:${port}/auth/google/callback`;
}

async function fetchGmailMessages(auth) {
  const gmail = google.gmail({ version: "v1", auth });
  const maxMessages = getIntEnv("MAX_GMAIL_MESSAGES", 100);
  const messages = [];
  let pageToken;

  while (messages.length < maxMessages) {
    const remaining = maxMessages - messages.length;
    const listResponse = await gmail.users.messages.list({
      userId: "me",
      maxResults: Math.min(100, remaining),
      pageToken,
      includeSpamTrash: false,
    });

    const pageMessages = listResponse.data.messages || [];
    if (pageMessages.length === 0) break;

    const details = await Promise.all(
      pageMessages.map((message) =>
        gmail.users.messages.get({
          userId: "me",
          id: message.id,
          format: "full",
        }),
      ),
    );

    for (const detail of details) {
      messages.push(normalizeGmailMessage(detail.data));
    }

    pageToken = listResponse.data.nextPageToken;
    if (!pageToken) break;
  }

  return messages;
}

async function fetchCalendarEvents(auth) {
  const calendar = google.calendar({ version: "v3", auth });
  const maxEvents = getIntEnv("MAX_CALENDAR_EVENTS_PER_CALENDAR", 100);
  const calendarListResponse = await calendar.calendarList.list({
    maxResults: 250,
  });

  const calendars = calendarListResponse.data.items || [];
  const withEvents = await Promise.all(
    calendars.map(async (item) => {
      const events = [];
      let pageToken;

      while (events.length < maxEvents) {
        const response = await calendar.events.list({
          calendarId: item.id,
          maxResults: Math.min(250, maxEvents - events.length),
          pageToken,
          singleEvents: true,
          orderBy: "startTime",
        });

        events.push(...(response.data.items || []).map(normalizeCalendarEvent));
        pageToken = response.data.nextPageToken;
        if (!pageToken) break;
      }

      return {
        id: item.id,
        summary: item.summary,
        primary: Boolean(item.primary),
        accessRole: item.accessRole,
        events,
      };
    }),
  );

  return withEvents;
}

function normalizeGmailMessage(message) {
  const headers = Object.fromEntries(
    (message.payload?.headers || []).map((header) => [header.name.toLowerCase(), header.value]),
  );

  return {
    id: message.id,
    threadId: message.threadId,
    historyId: message.historyId,
    internalDate: message.internalDate ? new Date(Number(message.internalDate)).toISOString() : null,
    from: headers.from || "",
    to: headers.to || "",
    subject: headers.subject || "(no subject)",
    date: headers.date || "",
    snippet: message.snippet || "",
    text: extractMessageText(message.payload),
  };
}

function normalizeCalendarEvent(event) {
  return {
    id: event.id,
    status: event.status,
    summary: event.summary || "(no title)",
    description: event.description || "",
    location: event.location || "",
    start: event.start?.dateTime || event.start?.date || null,
    end: event.end?.dateTime || event.end?.date || null,
    htmlLink: event.htmlLink || "",
    attendees: (event.attendees || []).map((attendee) => ({
      email: attendee.email,
      displayName: attendee.displayName,
      responseStatus: attendee.responseStatus,
    })),
  };
}

function extractMessageText(payload) {
  const textPart = findMimePart(payload, "text/plain") || findMimePart(payload, "text/html");
  if (!textPart?.body?.data) return "";

  const decoded = Buffer.from(textPart.body.data, "base64url").toString("utf8");
  return textPart.mimeType === "text/html" ? stripHtml(decoded) : decoded;
}

function findMimePart(part, mimeType) {
  if (!part) return null;
  if (part.mimeType === mimeType && part.body?.data) return part;

  for (const child of part.parts || []) {
    const found = findMimePart(child, mimeType);
    if (found) return found;
  }

  return null;
}

function stripHtml(html) {
  return html
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function getIntEnv(name, fallback) {
  const value = Number(process.env[name]);
  return Number.isFinite(value) && value > 0 ? value : fallback;
}
