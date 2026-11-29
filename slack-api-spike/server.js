import "dotenv/config";

import crypto from "node:crypto";
import fs from "node:fs";
import https from "node:https";
import express from "express";
import session from "express-session";

const app = express();
const port = Number(process.env.PORT || 5051);

const botScopes = [
  "channels:read",
  "channels:history",
  "channels:join",
  "groups:read",
  "groups:history",
  "im:read",
  "im:history",
  "mpim:read",
  "mpim:history",
  "users:read",
];

app.use(
  session({
    name: "slack-api-spike.sid",
    secret: process.env.SESSION_SECRET || "dev-slack-api-spike-secret",
    resave: false,
    saveUninitialized: false,
    cookie: { httpOnly: true, sameSite: "lax", secure: false },
  }),
);
app.use(express.static("public"));

app.get("/auth/slack", (req, res) => {
  if (!isConfigured()) {
    return res.status(500).send("Missing SLACK_CLIENT_ID or SLACK_CLIENT_SECRET. Copy .env.example to .env first.");
  }
  if (!getRedirectUri().startsWith("https://")) {
    return res.status(500).send("Slack requires an HTTPS redirect URI. Configure SLACK_REDIRECT_URI and local TLS certificate paths.");
  }

  const state = crypto.randomBytes(24).toString("hex");
  req.session.slackOAuthState = state;
  const params = new URLSearchParams({
    client_id: process.env.SLACK_CLIENT_ID,
    scope: botScopes.join(","),
    redirect_uri: getRedirectUri(),
    state,
  });
  return res.redirect(`https://slack.com/oauth/v2/authorize?${params}`);
});

app.get("/auth/slack/callback", async (req, res, next) => {
  try {
    const { code, state, error, error_description: errorDescription } = req.query;
    if (error) {
      return res.status(400).send(`Slack returned an OAuth error: ${escapeHtml(errorDescription || error)}`);
    }
    if (!code || !state || state !== req.session.slackOAuthState) {
      return res.status(400).send("Invalid OAuth callback.");
    }

    const result = await slackOAuthExchange({
      code: String(code),
      client_id: process.env.SLACK_CLIENT_ID,
      client_secret: process.env.SLACK_CLIENT_SECRET,
      redirect_uri: getRedirectUri(),
    });
    req.session.slack = {
      accessToken: result.access_token,
      team: result.team || null,
      authedUser: result.authed_user || null,
      scope: result.scope || "",
    };
    req.session.slackOAuthState = null;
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
    connected: Boolean(req.session.slack?.accessToken),
    configured: isConfigured(),
    redirectUri: getRedirectUri(),
    scopes: botScopes,
  });
});

app.get("/api/slack-data", async (req, res, next) => {
  try {
    const token = req.session.slack?.accessToken;
    if (!token) return res.status(401).json({ detail: "Install the Slack app first." });

    const [auth, conversations] = await Promise.all([
      slackApi("auth.test", {}, token),
      listConversations(token),
    ]);
    const userNames = new Map();
    const withMessages = await Promise.all(
      conversations.map(async (conversation) => {
        try {
          if (!conversation.is_private && !conversation.is_im && !conversation.is_mpim) {
            await slackApi("conversations.join", { channel: conversation.id }, token);
          }
          const response = await slackApi(
            "conversations.history",
            { channel: conversation.id, limit: getIntEnv("MAX_MESSAGES_PER_CONVERSATION", 25) },
            token,
          );
          return {
            ...normalizeConversation(conversation),
            messages: (response.messages || []).map((message) => normalizeMessage(message, userNames)),
          };
        } catch (error) {
          return { ...normalizeConversation(conversation), messages: [], error: error.message };
        }
      }),
    );

    return res.json({
      workspace: { id: auth.team_id, name: auth.team, user: auth.user },
      conversations: withMessages,
      limits: {
        maxConversations: getIntEnv("MAX_CONVERSATIONS", 20),
        maxMessagesPerConversation: getIntEnv("MAX_MESSAGES_PER_CONVERSATION", 25),
      },
    });
  } catch (error) {
    return next(error);
  }
});

app.use((error, _req, res, _next) => {
  console.error(error);
  res.status(500).json({ detail: error.message || "Unexpected server error." });
});

startServer();

function startServer() {
  const keyPath = process.env.HTTPS_KEY_PATH;
  const certPath = process.env.HTTPS_CERT_PATH;
  const secureRedirect = getRedirectUri().startsWith("https://");
  if (secureRedirect && (!keyPath || !certPath)) {
    throw new Error("HTTPS redirect configured but HTTPS_KEY_PATH and HTTPS_CERT_PATH are missing.");
  }

  if (keyPath && certPath) {
    https.createServer({ key: fs.readFileSync(keyPath), cert: fs.readFileSync(certPath) }, app).listen(port, () => {
      console.log(`Slack API spike running at https://localhost:${port}`);
      console.log(`OAuth redirect URI: ${getRedirectUri()}`);
    });
    return;
  }

  app.listen(port, () => {
    console.log(`Slack API spike running at http://localhost:${port}`);
    console.log("Slack OAuth is disabled until an HTTPS redirect URI and certificate are configured.");
    console.log(`OAuth redirect URI: ${getRedirectUri()}`);
  });
}

function isConfigured() {
  return Boolean(process.env.SLACK_CLIENT_ID && process.env.SLACK_CLIENT_SECRET);
}

function getRedirectUri() {
  return process.env.SLACK_REDIRECT_URI || `http://localhost:${port}/auth/slack/callback`;
}

async function slackApi(method, body, token) {
  const response = await fetch(`https://slack.com/api/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json; charset=utf-8", ...(token ? { authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(`Slack ${method} failed: ${data.error || response.statusText}`);
  return data;
}

async function slackOAuthExchange(body) {
  const response = await fetch("https://slack.com/api/oauth.v2.access", {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams(body),
  });
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(`Slack oauth.v2.access failed: ${data.error || response.statusText}`);
  return data;
}

async function listUsers(token) {
  const users = [];
  let cursor;
  while (users.length < getIntEnv("MAX_CONVERSATIONS", 20) * 10) {
    const response = await slackApi("users.list", { limit: 200, cursor }, token);
    users.push(...(response.members || []));
    cursor = response.response_metadata?.next_cursor;
    if (!cursor) break;
  }
  return users;
}

async function listConversations(token) {
  const conversations = [];
  let cursor;
  const max = getIntEnv("MAX_CONVERSATIONS", 20);
  while (conversations.length < max) {
    const response = await slackApi(
      "conversations.list",
      {
        limit: Math.min(100, max - conversations.length),
        cursor,
        exclude_archived: true,
        types: "public_channel,private_channel,mpim,im",
      },
      token,
    );
    conversations.push(...(response.channels || []));
    cursor = response.response_metadata?.next_cursor;
    if (!cursor) break;
  }
  return conversations.slice(0, max);
}

function normalizeConversation(conversation) {
  return {
    id: conversation.id,
    name: conversation.name || conversation.user || conversation.id,
    isPrivate: Boolean(conversation.is_private),
    isIm: Boolean(conversation.is_im),
    isMpim: Boolean(conversation.is_mpim),
    memberCount: conversation.num_members || null,
  };
}

function normalizeMessage(message, userNames) {
  return {
    id: message.ts,
    timestamp: message.ts ? new Date(Number(message.ts) * 1000).toISOString() : null,
    user: userNames.get(message.user) || message.username || message.user || "Unknown user",
    text: message.text || "",
    threadTimestamp: message.thread_ts || null,
    replyCount: message.reply_count || 0,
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
