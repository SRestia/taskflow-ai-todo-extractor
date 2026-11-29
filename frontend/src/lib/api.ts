import type { CalendarPayload, DuplicateResolution, DuplicateResolutionResult, ImportantSender, ImportantSenderPayload, OAuthStartResult, ProtectedTimeRule, ProtectedTimeRulePayload, SourceConnection, Task, TaskStatus, TaskUpdatePayload, TextImportPayload, TextImportResult, TimePreference, TodayTaskPayload } from "../types/api";
import type { AddonStatus, AiSettings, AiSettingsUpdate, AiStatus, DeletedTask, ImportSummary, SessionPayload, TaskDeletion } from "../types/api";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";
export const SESSION_EXPIRED_EVENT = "taskflow-session-expired";
const pendingRequests = new Set<AbortController>();
let sessionGeneration = 0;
let csrfToken: string | null = null;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export function resetApiSession(token?: string) {
  sessionGeneration += 1;
  pendingRequests.forEach((controller) => controller.abort());
  pendingRequests.clear();
  csrfToken = token || null;
}

function assertCurrentSession(generation: number) {
  if (generation !== sessionGeneration) throw new DOMException("Account changed", "AbortError");
}

function currentCsrfToken() {
  // Concurrent bootstrap responses or another tab's login can rotate the cookie.
  const cookie = document.cookie.split(";").map((value) => value.trim()).find((value) => value.startsWith("csrftoken="));
  return cookie ? decodeURIComponent(cookie.slice("csrftoken=".length)) : csrfToken;
}

function errorMessage(body: unknown): string {
  if (typeof body === "string") return body;
  if (Array.isArray(body)) return body.map(errorMessage).join(" ");
  if (body && typeof body === "object") {
    if ("detail" in body) return errorMessage(body.detail);
    return Object.values(body).map(errorMessage).join(" ");
  }
  return "The request could not be completed.";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const generation = sessionGeneration;
  const controller = new AbortController();
  pendingRequests.add(controller);
  try {
    const headers = new Headers(init?.headers);
    if (!(init?.body instanceof FormData)) headers.set("Content-Type", "application/json");
    const method = (init?.method ?? "GET").toUpperCase();
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      if (!currentCsrfToken()) await fetchSession();
      assertCurrentSession(generation);
      headers.set("X-CSRFToken", currentCsrfToken() ?? "");
    }
    const response = await fetch(`${API_BASE}${path}`, {
      ...init, headers, credentials: "include", cache: "no-store",
      signal: controller.signal,
    });
    const body = response.status === 204 ? undefined : response.headers.get("content-type")?.includes("application/json")
      ? await response.json() : null;
    assertCurrentSession(generation);
    if (!response.ok) {
      if (response.status === 401 && !path.startsWith("/api/v1/auth/")) window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
      throw new ApiError(response.status, body ? errorMessage(body) : "The request was rejected. Refresh the page and try again.");
    }
    if (path.startsWith("/api/v1/auth/") && body?.csrf_token) csrfToken = body.csrf_token;
    return body as T;
  } finally {
    pendingRequests.delete(controller);
  }
}

export function fetchSession() {
  return request<SessionPayload>("/api/v1/auth/session/");
}

export function signIn(payload: { username: string; password: string }) {
  return request<SessionPayload>("/api/v1/auth/login/", { method: "POST", body: JSON.stringify(payload) });
}

export function registerAccount(payload: { username: string; password: string; password_confirm: string }) {
  return request<SessionPayload>("/api/v1/auth/register/", { method: "POST", body: JSON.stringify(payload) });
}

export function signOut() {
  return request<SessionPayload>("/api/v1/auth/logout/", { method: "POST", body: "{}" });
}

export function fetchTasks(filters: { status?: string; priority?: string; source?: string; is_starred?: "true" | "false" }) {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  return request<Task[]>(`/api/v1/tasks/${params.size ? `?${params}` : ""}`);
}

export function patchTaskStatus(id: number, status: TaskStatus) {
  return request<Task>(`/api/v1/tasks/${id}/`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

/** Keep a task as it is although a reminder (rest time, recurring or updated invite) still applies. */
export function acknowledgeTaskReview(id: number) {
  return request<Task>(`/api/v1/tasks/${id}/acknowledge-review/`, { method: "POST" });
}

export function updateTask(id: number, payload: TaskUpdatePayload) {
  return request<Task>(`/api/v1/tasks/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteTask(id: number) {
  return request<TaskDeletion>(`/api/v1/tasks/${id}/delete/`, { method: "POST", body: "{}" });
}

export function fetchDeletedTasks() {
  return request<DeletedTask[]>("/api/v1/tasks/bin/");
}

export function restoreTask(id: number) {
  return request<Task>(`/api/v1/tasks/${id}/restore/`, { method: "POST", body: "{}" });
}

export function undoDeleteTask(id: number, undoToken: string) {
  return request<Task>(`/api/v1/tasks/${id}/undo-delete/`, {
    method: "POST", body: JSON.stringify({ undo_token: undoToken }),
  });
}

export function createTask(payload: TaskUpdatePayload) {
  return request<Task>("/api/v1/tasks/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchCalendar(start: string, end: string, timezone: string) {
  const params = new URLSearchParams({ start, end, timezone });
  return request<CalendarPayload>(`/api/v1/calendar/?${params}`);
}

export function fetchTodayTasks(date: string, timezone: string) {
  const params = new URLSearchParams({ date, timezone });
  return request<TodayTaskPayload>(`/api/v1/tasks/today/?${params}`);
}

export function fetchTimePreference() {
  return request<TimePreference>("/api/v1/preferences/timezone/");
}

export function updateTimePreference(payload: { timezone: string; auto_timezone: boolean }) {
  return request<TimePreference>("/api/v1/preferences/timezone/", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function acknowledgeRestScheduleReminder() {
  return request<TimePreference>("/api/v1/preferences/timezone/", {
    method: "PATCH",
    body: JSON.stringify({ acknowledge_rest_schedule: true }),
  });
}

export function resolveDuplicateCandidate(id: number, action: DuplicateResolution, targetTaskId: number) {
  return request<DuplicateResolutionResult>(`/api/v1/duplicate-candidates/${id}/resolve/`, {
    method: "POST",
    body: JSON.stringify({ action, target_task_id: targetTaskId }),
  });
}

export function importText(payload: TextImportPayload) {
  return request<TextImportResult>("/api/v1/import/text/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function importFile(payload: { file: File; subject?: string; content?: string }) {
  const body = new FormData();
  body.append("file", payload.file);
  if (payload.subject) body.append("subject", payload.subject);
  if (payload.content) body.append("content", payload.content);
  return request<TextImportResult>("/api/v1/import/file/", { method: "POST", body });
}

export function fetchImportantReminders() {
  return request<Task[]>("/api/v1/tasks/important-reminders/");
}

export function fetchImportantSenders() {
  return request<ImportantSender[]>("/api/v1/preferences/important-senders/");
}

export function createImportantSender(payload: ImportantSenderPayload) {
  return request<ImportantSender>("/api/v1/preferences/important-senders/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteImportantSender(id: number) {
  return request<void>(`/api/v1/preferences/important-senders/${id}/`, { method: "DELETE" });
}

export function fetchImports() {
  return request<ImportSummary[]>("/api/v1/imports/");
}

export function fetchImport(id: number) {
  return request<TextImportResult>(`/api/v1/imports/${id}/`);
}

export function retryImport(id: number) {
  return request<TextImportResult>(`/api/v1/imports/${id}/retry/`, { method: "POST", body: "{}" });
}

export function fetchConnections() {
  return request<SourceConnection[]>("/api/v1/connections/");
}

export function fetchAiStatus() {
  return request<AiStatus>("/api/v1/ai/status/");
}

export function resetAiUsage() {
  return request<AiStatus>("/api/v1/ai/status/reset/", { method: "POST" });
}

export function fetchAiSettings() {
  return request<AiSettings>("/api/v1/ai/settings/");
}

export function updateAiSettings(payload: AiSettingsUpdate) {
  return request<AiSettings>("/api/v1/ai/settings/", { method: "PUT", body: JSON.stringify(payload) });
}

export function verifyAiKey(provider: string) {
  return request<{ ok: boolean; message: string }>("/api/v1/ai/settings/verify/", { method: "POST", body: JSON.stringify({ provider }) });
}

export function fetchLocalModel() {
  return request<AddonStatus>("/api/v1/ai/local-model/");
}

export function fetchLocalOcr() {
  return request<AddonStatus>("/api/v1/ai/local-ocr/");
}

export function installLocalOcr() {
  return request<AddonStatus>("/api/v1/ai/local-ocr/install/", { method: "POST", body: JSON.stringify({}) });
}

export function removeLocalOcr() {
  return request<AddonStatus>("/api/v1/ai/local-ocr/", { method: "DELETE" });
}

export function removeLocalModel() {
  return request<AddonStatus>("/api/v1/ai/local-model/", { method: "DELETE" });
}

export function installLocalModel() {
  return request<AddonStatus>("/api/v1/ai/local-model/install/", { method: "POST", body: JSON.stringify({}) });
}

export function mockConnect(id: number) {
  return request<SourceConnection>(`/api/v1/connections/${id}/mock-connect/`, { method: "POST", body: JSON.stringify({}) });
}

export function mockSync(id: number) {
  return request<{ raw_item_id: number; created: boolean; connection: SourceConnection }>(`/api/v1/connections/${id}/mock-sync/`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function startOAuthConnection(id: number) {
  return request<OAuthStartResult>(`/api/v1/connections/${id}/oauth/start/`, { method: "POST", body: JSON.stringify({}) });
}

export function apiSync(id: number) {
  return request<{ detail: string; run_id: number; status: string }>(`/api/v1/connections/${id}/api-sync/`, { method: "POST", body: JSON.stringify({}) });
}

export function disconnectSource(id: number) {
  return request<SourceConnection>(`/api/v1/connections/${id}/disconnect/`, { method: "POST", body: "{}" });
}

export function fetchProtectedTimeRules() {
  return request<ProtectedTimeRule[]>("/api/v1/preferences/protected-time/");
}

export function createProtectedTimeRule(payload: ProtectedTimeRulePayload) {
  return request<ProtectedTimeRule>("/api/v1/preferences/protected-time/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateProtectedTimeRule(id: number, payload: Partial<ProtectedTimeRulePayload>) {
  return request<ProtectedTimeRule>(`/api/v1/preferences/protected-time/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteProtectedTimeRule(id: number) {
  return request<void>(`/api/v1/preferences/protected-time/${id}/`, { method: "DELETE" });
}
