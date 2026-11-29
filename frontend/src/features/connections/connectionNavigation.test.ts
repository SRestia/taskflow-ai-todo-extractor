import { describe, expect, it } from "vitest";
import type { SourceConnection } from "../../types/api";
import { connectionEntryUrl } from "./connectionNavigation";

const source = (url?: string | null) => ({ oauth_entry_url: url }) as SourceConnection;

describe("provider connection entrance", () => {
  it("requires a navigation before cross-origin authorization", () => {
    const entry = "https://127.0.0.1:5174/connections?setup=slack";
    expect(connectionEntryUrl(source(entry), "http://127.0.0.1:5173")).toBe(entry);
    expect(connectionEntryUrl(source(entry), "https://127.0.0.1:5174")).toBeNull();
    expect(connectionEntryUrl(source(), "https://127.0.0.1:5174")).toBeNull();
  });

  it("rejects non-application navigation targets", () => {
    for (const url of ["javascript:alert(1)", "https://user:secret@example.test/connections", "https://example.test/other", "https://example.test/connections#fragment"]) {
      expect(() => connectionEntryUrl(source(url), "http://127.0.0.1:5173")).toThrow("Invalid provider connection page");
    }
  });
});
