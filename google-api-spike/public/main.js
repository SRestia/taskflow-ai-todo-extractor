const statusEl = document.querySelector("#status");
const gmailList = document.querySelector("#gmailList");
const calendarList = document.querySelector("#calendarList");
const gmailCount = document.querySelector("#gmailCount");
const calendarCount = document.querySelector("#calendarCount");
const refreshButton = document.querySelector("#refreshButton");
const logoutButton = document.querySelector("#logoutButton");

refreshButton.addEventListener("click", loadGoogleData);
logoutButton.addEventListener("click", async () => {
  await fetch("/auth/logout", { method: "POST" });
  location.reload();
});

await loadStatus();

async function loadStatus() {
  const status = await fetchJson("/api/status");
  if (!status.configured) {
    statusEl.textContent = `Missing Google OAuth credentials. Add .env values and use redirect URI: ${status.redirectUri}`;
    return;
  }
  if (!status.connected) {
    statusEl.textContent = "Not connected. Click Connect Google.";
    return;
  }
  statusEl.textContent = "Connected. Loading Gmail and Calendar...";
  await loadGoogleData();
}

async function loadGoogleData() {
  try {
    setLoading();
    const data = await fetchJson("/api/google-data");
    renderGmail(data.gmail || []);
    renderCalendars(data.calendars || []);
    statusEl.textContent = `Loaded with limits: ${data.limits.maxGmailMessages} Gmail messages, ${data.limits.maxCalendarEventsPerCalendar} events per calendar.`;
  } catch (error) {
    statusEl.textContent = error.message;
  }
}

function setLoading() {
  gmailList.innerHTML = "<p class=\"empty\">Loading Gmail...</p>";
  calendarList.innerHTML = "<p class=\"empty\">Loading Calendar...</p>";
}

function renderGmail(messages) {
  gmailCount.textContent = String(messages.length);
  gmailList.innerHTML = "";

  if (messages.length === 0) {
    gmailList.innerHTML = "<p class=\"empty\">No Gmail messages returned.</p>";
    return;
  }

  for (const message of messages) {
    const article = document.createElement("article");
    article.className = "item";
    article.innerHTML = `
      <div class="meta">${escapeHtml(message.from)} · ${formatDate(message.internalDate || message.date)}</div>
      <h3>${escapeHtml(message.subject)}</h3>
      <p>${escapeHtml(message.text || message.snippet || "")}</p>
    `;
    gmailList.append(article);
  }
}

function renderCalendars(calendars) {
  const totalEvents = calendars.reduce((sum, calendar) => sum + calendar.events.length, 0);
  calendarCount.textContent = String(totalEvents);
  calendarList.innerHTML = "";

  if (totalEvents === 0) {
    calendarList.innerHTML = "<p class=\"empty\">No calendar events returned.</p>";
    return;
  }

  for (const calendar of calendars) {
    const group = document.createElement("div");
    group.className = "calendarGroup";
    group.innerHTML = `<h3>${escapeHtml(calendar.summary || calendar.id)}${calendar.primary ? " · primary" : ""}</h3>`;

    for (const event of calendar.events) {
      const article = document.createElement("article");
      article.className = "item";
      article.innerHTML = `
        <div class="meta">${formatDate(event.start)} - ${formatDate(event.end)}</div>
        <h4>${escapeHtml(event.summary)}</h4>
        <p>${escapeHtml([event.location, event.description].filter(Boolean).join(" · "))}</p>
      `;
      group.append(article);
    }

    calendarList.append(group);
  }
}

async function fetchJson(url) {
  const response = await fetch(url);
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail || `Request failed: ${response.status}`);
  }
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
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}
