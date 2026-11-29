import { currentLanguage, t } from "../../lib/i18n";
import { clockLabel, dateLabel, zoneLabel } from "../../lib/taskDisplay";
import type { SourceConnection } from "../../types/api";

export function connectionState(connection: SourceConnection, requesting = false): { kind: "connected" | "syncing" | "failed" | "reauth" | "disconnecting"; label: string; tone: "green" | "amber" | "red"; reason?: string } {
  if (connection.authorization_status === "revocation_pending") return { kind: "disconnecting", label: t("Disconnecting...", "正在断开…"), tone: "amber", reason: connection.last_error };
  if (connection.authorization_status !== "authorized") return { kind: "reauth", label: t("Reconnect required", "需要重新连接"), tone: "amber" };
  if (requesting || connection.sync?.status === "queued" || connection.sync?.status === "started" || connection.status === "syncing") return { kind: "syncing", label: t("Syncing...", "同步中…"), tone: "green" };
  if (connection.status === "error" || connection.sync?.status === "failed") return { kind: "failed", label: t("Sync failed", "同步失败"), tone: "red", reason: connection.sync?.error_message || connection.last_error || t("Try syncing again.", "请重新同步。") };
  if (connection.status !== "connected") return { kind: "reauth", label: t("Reconnect required", "需要重新连接"), tone: "amber" };
  return { kind: "connected", label: t("Connected", "已连接"), tone: connection.sync_warning ? "amber" : "green" };
}

export function exactSyncTime(value: string | null, timeZone: string) {
  if (!value || !Number.isFinite(Date.parse(value))) return t("Never synced", "从未同步");
  const zone = zoneLabel(value, timeZone);
  const label = /^(GMT|UTC)[+-]/.test(zone) ? timeZone : zone;
  return `${dateLabel(value, timeZone)}, ${clockLabel(value, timeZone)} ${label}`;
}

export function syncAge(value: string | null, timeZone: string, now: number, absolute = false) {
  if (!value || !Number.isFinite(Date.parse(value))) return t("Never synced", "从未同步");
  const minutes = Math.max(0, Math.floor((now - Date.parse(value)) / 60000));
  if (!absolute && minutes < 1) return t("Synced just now", "刚刚同步");
  if (!absolute && minutes < 60) return t(`Synced ${minutes} min ago`, `${minutes} 分钟前同步`);
  if (!absolute && minutes < 1440) return t(`Synced ${Math.floor(minutes / 60)} h ago`, `${Math.floor(minutes / 60)} 小时前同步`);
  const locale = currentLanguage() === "zh" ? "zh-CN" : "en-US";
  const year = new Intl.DateTimeFormat(locale, { year: "numeric", timeZone });
  const date = new Intl.DateTimeFormat(locale, { month: "short", day: "numeric", ...(year.format(new Date(value)) !== year.format(new Date(now)) ? { year: "numeric" } as const : {}), timeZone }).format(new Date(value));
  return t(`Last synced ${date}`, `上次同步 ${date}`);
}
