const statusEl = document.querySelector("#status");
const messageList = document.querySelector("#messageList");
const eventList = document.querySelector("#eventList");
const messageCount = document.querySelector("#messageCount");
const eventCount = document.querySelector("#eventCount");
const refreshButton = document.querySelector("#refreshButton");
const logoutButton = document.querySelector("#logoutButton");

refreshButton.addEventListener("click", loadOutlookData);
logoutButton.addEventListener("click", async () => {
  await fetch("/auth/logout", { method: "POST" });
  location.reload();
});

await loadStatus();

async function loadStatus() {
  try {
    const status = await fetchJson("/api/status");
    if (!status.configured) {
      statusEl.textContent = `Missing Microsoft credentials. Add .env values and use redirect URI: ${status.redirectUri}`;
      return;
    }
    if (!status.connected) {
      statusEl.textContent = "Not connected. Click Connect Microsoft.";
      return;
    }
    statusEl.textContent = "Connected. Loading Outlook and Calendar...";
    await loadOutlookData();
  } catch (error) {
    statusEl.textContent = error.message;
  }
}

async function loadOutlookData() {
  try {
    setLoading();
    const data = await fetchJson("/api/outlook-data");
    renderMessages(data.messages || []);
    renderEvents(data.events || []);
    const person = data.profile?.displayName || data.profile?.mail || data.profile?.userPrincipalName || "Microsoft 365";
    statusEl.textContent = `Loaded ${data.messages?.length || 0} messages and ${data.events?.length || 0} events for ${person}.`;
  } catch (error) {
    statusEl.textContent = error.message;
  }
}

function setLoading() {
  messageList.innerHTML = '<p class="empty">Loading Outlook mail...</p>';
  eventList.innerHTML = '<p class="empty">Loading Calendar...</p>';
}

function renderMessages(messages) {
  messageCount.textContent = String(messages.length);
  messageList.innerHTML = "";
  if (!messages.length) {
    messageList.innerHTML = '<p class="empty">No Outlook messages returned.</p>';
    return;
  }
  for (const message of messages) {
    const article = document.createElement("article");
    article.className = "item";
    article.innerHTML = `
      <div class="meta">${escapeHtml(message.fromName || message.from)} · ${formatDate(message.receivedDateTime)}${message.isRead ? "" : " · unread"}</div>
      <h3>${escapeHtml(message.subject)}</h3>
      <p>${escapeHtml(stripHtml(message.body || message.preview))}</p>
      ${message.webLink ? `<a class="itemLink" href="${escapeHtml(message.webLink)}" target="_blank" rel="noreferrer">Open in Outlook</a>` : ""}
    `;
    messageList.append(article);
  }
}

function renderEvents(events) {
  eventCount.textContent = String(events.length);
  eventList.innerHTML = "";
  if (!events.length) {
    eventList.innerHTML = '<p class="empty">No calendar events returned.</p>';
    return;
  }
  for (const event of events) {
    const article = document.createElement("article");
    article.className = "item";
    article.innerHTML = `
      <div class="meta">${formatDate(event.start)} - ${formatDate(event.end)}${event.isCancelled ? " · cancelled" : ""}</div>
      <h3>${escapeHtml(event.subject)}</h3>
      <p>${escapeHtml([event.location, event.organizer].filter(Boolean).join(" · "))}</p>
      ${event.webLink ? `<a class="itemLink" href="${escapeHtml(event.webLink)}" target="_blank" rel="noreferrer">Open in Calendar</a>` : ""}
    `;
    eventList.append(article);
  }
}

async function fetchJson(url) {
  const response = await fetch(url);
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || `Request failed: ${response.status}`);
  return data;
}

function stripHtml(value) {
  return String(value || "")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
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
