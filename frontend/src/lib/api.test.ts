import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createTask, fetchSession, fetchTasks, resetApiSession, SESSION_EXPIRED_EVENT, signIn, startOAuthConnection } from "./api";

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("session-safe API requests", () => {
  beforeEach(() => { resetApiSession(); document.cookie = "csrftoken=; Max-Age=0; Path=/"; });
  afterEach(() => { resetApiSession(); document.cookie = "csrftoken=; Max-Age=0; Path=/"; vi.unstubAllGlobals(); });

  it("shows the actionable error without dumping connection metadata", async () => {
    resetApiSession("csrf-current");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Missing OAuth settings: SOURCE_TOKEN_ENCRYPTION_KEYS", configured: false, connection: { id: 123, status: "error" } }, 400)));
    await expect(startOAuthConnection(1)).rejects.toMatchObject({ message: "Missing OAuth settings: SOURCE_TOKEN_ENCRYPTION_KEYS" });
  });

  it("uses cookies, no caching, and a bootstrapped CSRF token", async () => {
    const fetch = vi.fn().mockResolvedValueOnce(json({ user: null, csrf_token: "csrf-a" }))
      .mockResolvedValueOnce(json({ id: 1, title: "Own task" }, 201));
    vi.stubGlobal("fetch", fetch);
    await createTask({ title: "Own task" });
    expect(fetch.mock.calls[0][0]).toBe("/api/v1/auth/session/");
    const options = fetch.mock.calls[1][1] as RequestInit;
    expect(options.credentials).toBe("include");
    expect(options.cache).toBe("no-store");
    expect(new Headers(options.headers).get("X-CSRFToken")).toBe("csrf-a");
  });

  it("rejects stale responses even when a transport ignores cancellation", async () => {
    let finish!: (response: Response) => void;
    const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(() => new Promise((resolve) => { finish = resolve; }));
    vi.stubGlobal("fetch", fetch);
    const old = fetchTasks({});
    const rejected = expect(old).rejects.toMatchObject({ name: "AbortError" });
    const signal = fetch.mock.calls[0][1].signal;
    resetApiSession("csrf-b");
    expect(signal?.aborted).toBe(true);
    finish(json([{ id: 1, title: "Alice private task" }]));
    await rejected;
  });

  it("expires a business session on 401 but leaves failed login on the form", async () => {
    const expired = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => json({ detail: "Not authenticated" }, 401)));
    try {
      await expect(fetchTasks({})).rejects.toMatchObject({ status: 401 });
      expect(expired).toHaveBeenCalledOnce();
      resetApiSession("csrf-current");
      await expect(signIn({ username: "bob", password: "test-placeholder" })).rejects.toMatchObject({ status: 401 });
      expect(expired).toHaveBeenCalledOnce();
    } finally { window.removeEventListener(SESSION_EXPIRED_EVENT, expired); }
  });

  it("does not copy a previous account's CSRF token to the next account", async () => {
    const fetch = vi.fn().mockResolvedValueOnce(json({ user: { id: 1, username: "alice" }, csrf_token: "alice-token" }))
      .mockResolvedValueOnce(json({ user: { id: 2, username: "bob" }, csrf_token: "bob-token" }))
      .mockResolvedValueOnce(json({ id: 2 }, 201));
    vi.stubGlobal("fetch", fetch);
    await fetchSession();
    resetApiSession();
    await createTask({ title: "Bob task" });
    expect(new Headers((fetch.mock.calls[2][1] as RequestInit).headers).get("X-CSRFToken")).toBe("bob-token");
  });

  it("uses the latest cookie if concurrent bootstraps or another tab rotated CSRF", async () => {
    resetApiSession("stale-bootstrap-token");
    document.cookie = "csrftoken=current-browser-cookie; Path=/";
    const fetch = vi.fn().mockResolvedValue(json({ id: 1 }, 201));
    vi.stubGlobal("fetch", fetch);
    await createTask({ title: "Own task" });
    expect(new Headers((fetch.mock.calls[0][1] as RequestInit).headers).get("X-CSRFToken")).toBe("current-browser-cookie");
  });
});
