import { describe, expect, it } from "vitest";
import { connectionState, exactSyncTime, syncAge } from "./connectionDisplay";
import type { SourceConnection } from "../../types/api";

const zone = "Australia/Sydney";
const now = Date.parse("2026-10-05T04:00:00Z");
describe("connection sync timestamps", () => {
  it("uses relative minutes and hours", () => {
    expect(syncAge("2026-10-05T03:55:00Z", zone, now)).toBe("Synced 5 min ago");
    expect(syncAge("2026-10-05T01:00:00Z", zone, now)).toBe("Synced 3 h ago");
  });
  it("uses a date for older timestamps or reauthorization", () => {
    expect(syncAge("2026-10-02T14:00:00Z", zone, now)).toBe("Last synced Oct 3");
    expect(syncAge("2026-10-05T03:55:00Z", zone, now, true)).toBe("Last synced Oct 5");
    expect(syncAge("2025-10-05T03:55:00Z", zone, now)).toBe("Last synced Oct 5, 2025");
  });
  it("handles absent, malformed and slightly future timestamps", () => {
    expect(syncAge(null, zone, now)).toBe("Never synced");
    expect(syncAge("invalid", zone, now)).toBe("Never synced");
    expect(syncAge("2026-10-05T04:01:00Z", zone, now)).toBe("Synced just now");
    expect(exactSyncTime(null, zone)).toBe("Never synced");
  });
  it("uses regional timezone names and does not expose GMT offsets", () => {
    expect(exactSyncTime("2026-10-05T03:55:00Z", zone)).toBe("Oct 5, 2026, 2:55 PM AEDT");
    expect(exactSyncTime("2026-07-05T03:55:00Z", zone)).toBe("Jul 5, 2026, 1:55 PM AEST");
    expect(exactSyncTime("2026-10-05T03:55:00Z", "Asia/Shanghai")).not.toContain("GMT+");
  });
});
describe("connection state precedence", () => {
  const base = { authorization_status: "authorized", status: "connected" } as SourceConnection;
  it("gives revocation and expired authorization precedence over an old sync run", () => {
    const stale = { ...base, sync: { status: "started" } as NonNullable<SourceConnection["sync"]> };
    expect(connectionState({ ...stale, authorization_status: "reauth_required" }).kind).toBe("reauth");
    expect(connectionState({ ...stale, authorization_status: "revocation_pending" }).kind).toBe("disconnecting");
  });
  it("marks warnings amber without changing the sync action", () => {
    expect(connectionState({ ...base, sync_warning: "Partial results" })).toEqual({ kind: "connected", label: "Connected", tone: "amber" });
  });
});
