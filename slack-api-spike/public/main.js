const statusEl = document.querySelector("#status");
const conversationList = document.querySelector("#conversationList");
const messageList = document.querySelector("#messageList");
const conversationCount = document.querySelector("#conversationCount");
const messageCount = document.querySelector("#messageCount");
const refreshButton = document.querySelector("#refreshButton");
const logoutButton = document.querySelector("#logoutButton");

refreshButton.addEventListener("click", loadSlackData);
logoutButton.addEventListener("click", async () => {
  await fetch("/auth/logout", { method: "POST" });
  location.reload();
});

await loadStatus();

async function loadStatus() {
  try {
    const status = await fetchJson("/api/status");
    if (!status.configured) {
      statusEl.textContent = `Missing Slack credentials. Add .env values and use redirect URI: ${status.redirectUri}`;
      return;
    }
    if (!status.connected) {
      statusEl.textContent = "Not installed. Click Install Slack app.";
      return;
    }
    statusEl.textContent = "Installed. Loading conversations...";
    await loadSlackData();
  } catch (error) {
    statusEl.textContent = error.message;
  }
}

async function loadSlackData() {
  try {
    setLoading();
    const data = await fetchJson("/api/slack-data");
    const conversations = data.conversations || [];
    const messages = conversations.flatMap((conversation) =>
      (conversation.messages || []).map((message) => ({ ...message, conversation: conversation.name })),
    );
    renderConversations(conversations);
    renderMessages(messages);
    statusEl.textContent = `Loaded ${conversations.length} conversations from ${data.workspace?.name || "Slack"}.`;
  } catch (error) {
    statusEl.textContent = error.message;
  }
}

function setLoading() {
  conversationList.innerHTML = '<p class="empty">Loading conversations...</p>';
  messageList.innerHTML = '<p class="empty">Loading messages...</p>';
}

function renderConversations(conversations) {
  conversationCount.textContent = String(conversations.length);
  conversationList.innerHTML = "";
  if (!conversations.length) {
    conversationList.innerHTML = '<p class="empty">No conversations returned.</p>';
    return;
  }
  for (const conversation of conversations) {
    const article = document.createElement("article");
    article.className = "item";
    article.innerHTML = `
      <div class="meta">${conversation.isPrivate ? "Private" : "Public"}${conversation.memberCount ? ` · ${conversation.memberCount} members` : ""}</div>
      <h3>#${escapeHtml(conversation.name)}</h3>
      ${conversation.error ? `<p class="error">${escapeHtml(conversation.error)}</p>` : ""}
    `;
    conversationList.append(article);
  }
}

function renderMessages(messages) {
  messageCount.textContent = String(messages.length);
  messageList.innerHTML = "";
  if (!messages.length) {
    messageList.innerHTML = '<p class="empty">No messages returned.</p>';
    return;
  }
  for (const message of messages) {
    const article = document.createElement("article");
    article.className = "item";
    article.innerHTML = `
      <div class="meta">#${escapeHtml(message.conversation)} · ${escapeHtml(message.user)} · ${formatDate(message.timestamp)}</div>
      <p>${escapeHtml(message.text)}</p>
      ${message.replyCount ? `<div class="meta">${message.replyCount} replies</div>` : ""}
    `;
    messageList.append(article);
  }
}

async function fetchJson(url) {
  const response = await fetch(url);
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || `Request failed: ${response.status}`);
  return data;
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatDate(value) {
  if (!value) return "No date";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}
