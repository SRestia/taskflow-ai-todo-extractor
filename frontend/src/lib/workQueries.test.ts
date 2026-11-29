import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { isImportPending, refreshWorkQueries, workQueryKeys } from "./workQueries";

describe("work cache consistency", () => {
  it("refreshes all dates, ranges, filtered task lists and import results", async () => {
    const client = new QueryClient();
    workQueryKeys.forEach((key) => {
      client.setQueryData([key, "old-date"], {});
      client.setQueryData([key, "new-date"], {});
    });
    client.setQueryData(["time-preference"], {});
    await refreshWorkQueries(client, false);
    workQueryKeys.forEach((key) => {
      expect(client.getQueryState([key, "old-date"])?.isInvalidated).toBe(true);
      expect(client.getQueryState([key, "new-date"])?.isInvalidated).toBe(true);
    });
    expect(client.getQueryState(["time-preference"])?.isInvalidated).toBe(false);
    client.clear();
  });
  it("does not confuse queueing with no actionable tasks", () => {
    expect(isImportPending("queued")).toBe(true);
    expect(isImportPending("processing")).toBe(true);
    expect(isImportPending("failed")).toBe(false);
    expect(isImportPending("ignored")).toBe(false);
    expect(isImportPending("processed")).toBe(false);
  });
});
