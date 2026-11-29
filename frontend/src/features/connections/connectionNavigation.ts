import { t } from "../../lib/i18n";
import type { SourceConnection } from "../../types/api";

// Only navigate to the server-configured application entrance. OAuth state is
// created later, by a fresh user click on that origin with its own session/CSRF.
export function connectionEntryUrl(connection: SourceConnection, currentOrigin: string): string | null {
  if (!connection.oauth_entry_url) return null;
  try {
    const url = new URL(connection.oauth_entry_url);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.pathname !== "/connections" || url.hash) {
      throw new Error(t("Invalid provider connection page configuration.", "连接页面配置无效。"));
    }
    if (url.origin === currentOrigin) return null;
    return url.href;
  } catch {
    throw new Error(t("Invalid provider connection page configuration.", "连接页面配置无效。"));
  }
}

export function navigateToConnection(url: string): void {
  window.location.assign(url);
}
