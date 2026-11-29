import type { Task, TaskEvidence } from "../types/api";
import { currentLanguage, t } from "./i18n";
import { dateKeyForInstant } from "./timezone";

export type TaskSchedule = Pick<Task, "starts_at" | "ends_at" | "due_at" | "due_date"> & { time_interpretation?: Record<string, unknown> };
const DASH = " \u2013 ";

function clockParts(value: string, timeZone: string) {
  // Chinese uses a 24-hour clock, so it has no period.
  const zh = currentLanguage() === "zh";
  const options: Intl.DateTimeFormatOptions = zh ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" } : { hour: "numeric", minute: "2-digit", hour12: true };
  const parts = new Intl.DateTimeFormat("en-US", { ...options, timeZone }).formatToParts(new Date(value));
  const part = (name: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === name)?.value ?? "";
  return { clock: `${part("hour")}:${part("minute")}`, period: part("dayPeriod") };
}

export function clockLabel(value: string, timeZone: string) {
  const { clock, period } = clockParts(value, timeZone);
  return period ? `${clock} ${period}` : clock;
}

export function zoneLabel(value: string, timeZone: string) {
  // Locale choice lets Intl use familiar regional names instead of GMT offsets.
  const locales = timeZone.startsWith("Australia/") ? ["en-AU", "en-US"] : timeZone.startsWith("Europe/") ? ["en-GB", "en-US"] : ["en-US", "en-GB"];
  for (const locale of locales) {
    const name = new Intl.DateTimeFormat(locale, { timeZone, timeZoneName: "short" }).formatToParts(new Date(value)).find((part) => part.type === "timeZoneName")?.value;
    if (name && !/^(GMT|UTC)[+-]/.test(name)) return name;
  }
  return new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "short" }).formatToParts(new Date(value)).find((part) => part.type === "timeZoneName")?.value ?? timeZone;
}

export function dateLabel(value: string, timeZone: string) {
  return new Intl.DateTimeFormat(currentLanguage() === "zh" ? "zh-CN" : "en-US", { month: "short", day: "numeric", year: "numeric", timeZone }).format(new Date(value));
}

function dateSeparator() {
  return currentLanguage() === "zh" ? " " : ", ";
}

export function rangeLabel(start: string, end: string, timeZone: string, includeDate = false, includeZone = false) {
  const left = clockParts(start, timeZone);
  const right = clockParts(end, timeZone);
  const crossDay = dateKeyForInstant(start, timeZone) !== dateKeyForInstant(end, timeZone);
  const leftZone = zoneLabel(start, timeZone);
  const rightZone = zoneLabel(end, timeZone);
  const offsetChanged = leftZone !== rightZone;
  if (crossDay || offsetChanged) {
    const endpoint = (value: string, zone: string) => `${crossDay || includeDate ? `${dateLabel(value, timeZone)}${dateSeparator()}` : ""}${clockLabel(value, timeZone)}${includeZone || offsetChanged ? ` ${zone}` : ""}`;
    return `${endpoint(start, leftZone)}${DASH}${endpoint(end, rightZone)}`;
  }
  return `${includeDate ? `${dateLabel(start, timeZone)}${dateSeparator()}` : ""}${left.clock}${left.period === right.period ? "" : ` ${left.period}`}${DASH}${right.clock}${right.period ? ` ${right.period}` : ""}${includeZone ? ` ${leftZone}` : ""}`;
}

export function sourceTimeZone(task: TaskSchedule, planningZone: string): string | null {
  const metadata = task.time_interpretation;
  const value = metadata?.timezone_basis === "user_confirmed" ? metadata.planning_timezone : metadata?.source_timezone;
  if (typeof value !== "string" || metadata?.timezone_basis === "ambiguous") return null;
  try {
    const canonical = (zone: string) => new Intl.DateTimeFormat("en-US", { timeZone: zone }).resolvedOptions().timeZone;
    const normalized = value === "UTC" ? "UTC" : value.replace(/^UTC(?=[+-])/, "");
    return canonical(normalized) === canonical(planningZone) ? null : normalized;
  } catch { return null; }
}

export function scheduleLabel(task: TaskSchedule, timeZone: string, includeDate = false, includeZone = false): string {
  if (task.starts_at && task.ends_at) return rangeLabel(task.starts_at, task.ends_at, timeZone, includeDate, includeZone);
  if (task.due_at) return `${t("Due", "截止")} ${includeDate ? `${dateLabel(task.due_at, timeZone)}${dateSeparator()}` : ""}${clockLabel(task.due_at, timeZone)}${includeZone ? ` ${zoneLabel(task.due_at, timeZone)}` : ""}`;
  if (task.starts_at) return `${t("Starts", "开始")} ${includeDate ? `${dateLabel(task.starts_at, timeZone)}${dateSeparator()}` : ""}${clockLabel(task.starts_at, timeZone)}${includeZone ? ` ${zoneLabel(task.starts_at, timeZone)}` : ""}`;
  if (task.due_date) return `${t("Due", "截止")} ${dateLabel(`${task.due_date}T12:00:00Z`, "UTC")}`;
  return t("No exact time", "无具体时间");
}

export function isPastTask(task: TaskSchedule & { status?: string }, timeZone: string, now = Date.now()) {
  if (task.status === "completed") return true;
  // An unfinished deadline is overdue, not a faded past appointment.
  if (task.starts_at && task.ends_at) return Date.parse(task.ends_at) <= now;
  if (task.due_date) return task.due_date < dateKeyForInstant(new Date(now).toISOString(), timeZone);
  return false;
}

export function isOverdueTask(task: TaskSchedule & { status?: string }, timeZone: string, now = Date.now()) {
  if (task.status === "completed" || task.starts_at) return false;
  if (task.due_at) return Date.parse(task.due_at) < now;
  return !!task.due_date && task.due_date < dateKeyForInstant(new Date(now).toISOString(), timeZone);
}

export function compactTime(value: string, timeZone: string) {
  const { clock, period } = clockParts(value, timeZone);
  if (!period) return clock;
  return `${clock.endsWith(":00") ? clock.slice(0, -3) : clock}${period.toLowerCase()}`;
}

export function taskCount(count: number) { return t(`${count} ${count === 1 ? "task" : "tasks"}`, `${count} 个任务`); }

export interface SenderDisplay {
  name: string;
  email: string;
  isSelf: boolean;
  isZoom: boolean;
}

export function senderDisplay(evidence: TaskEvidence | undefined): SenderDisplay {
  const sender = evidence?.sender;
  return {
    name: sender?.name || sender?.email || "",
    email: sender?.email || "",
    isSelf: Boolean(sender?.is_self),
    isZoom: evidence?.provider === "zoom",
  };
}

export function sourceLink(evidence: TaskEvidence): string | null {
  try {
    const url = new URL(evidence.permalink);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) return null;
    if (evidence.provider === "gmail" && url.hostname === "mail.google.com") {
      if (!evidence.account?.email) return null;
      url.pathname = "/mail/";
      url.searchParams.set("authuser", evidence.account.email);
    }
    return url.href;
  } catch { return null; }
}
