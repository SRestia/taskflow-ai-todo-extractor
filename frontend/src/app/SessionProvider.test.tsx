import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, fetchSession, resetApiSession, SESSION_EXPIRED_EVENT, signIn, signOut } from "../lib/api";
import { SessionProvider } from "./SessionProvider";
import { useSession } from "./session";

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return { ...actual, fetchSession: vi.fn(), signIn: vi.fn(), signOut: vi.fn(), resetApiSession: vi.fn() };
});

const alice = { user: { id: 1, username: "alice" }, csrf_token: "alice-csrf" };
const bob = { user: { id: 2, username: "bob" }, csrf_token: "bob-csrf" };
const anonymous = { user: null, csrf_token: "anonymous-csrf" };
let clients: QueryClient[] = [];
let accountChanged: (() => void) | undefined;
let queriedUsers: number[] = [];

function Probe() {
  const { user, logout } = useSession();
  const client = useQueryClient();
  if (!clients.includes(client)) clients.push(client);
  const query = useQuery({ queryKey: ["private-tasks"], queryFn: async () => {
    queriedUsers.push(user.id);
    return `${user.username} private task`;
  } });
  return <div><span>{query.data}</span><button onClick={() => void logout()}>Sign out</button></div>;
}

describe("account boundaries", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clients = [];
    queriedUsers = [];
    accountChanged = undefined;
    vi.mocked(fetchSession).mockResolvedValue(alice);
    vi.mocked(signOut).mockResolvedValue(anonymous);
    vi.mocked(signIn).mockResolvedValue(bob);
    class Channel {
      set onmessage(handler: () => void) { accountChanged = handler; }
      postMessage() {}
      close() {}
    }
    vi.stubGlobal("BroadcastChannel", Channel);
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

  it("clears all caches before another account signs in", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    const old = clients[0];
    old.setQueryData(["calendar"], "alice private calendar");
    old.setQueryData(["preferences"], "alice private preferences");
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("form", { name: "Sign in" });
    expect(old.getQueryCache().getAll()).toHaveLength(0);
    expect(screen.queryByText("alice private task")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "bob" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "test-placeholder" } });
    fireEvent.submit(screen.getByRole("form", { name: "Sign in" }));
    await screen.findByText("bob private task");
    expect(screen.queryByText("alice private task")).not.toBeInTheDocument();
    expect(clients.at(-1)).not.toBe(old);
    expect(queriedUsers).toEqual([1, 2]);
  });

  it("hides data if logout fails and retries instead of restoring private views", async () => {
    vi.mocked(signOut).mockRejectedValueOnce(new Error("offline"));
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("alert");
    expect(screen.queryByText("alice private task")).not.toBeInTheDocument();
    expect(clients[0].getQueryCache().getAll()).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByRole("form", { name: "Sign in" });
    expect(signOut).toHaveBeenCalledTimes(2);
  });

  it("removes data when the session expires", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    act(() => window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)));
    await screen.findByRole("form", { name: "Sign in" });
    expect(clients[0].getQueryCache().getAll()).toHaveLength(0);
    expect(resetApiSession).toHaveBeenCalled();
  });

  it("treats an already expired logout session as signed out", async () => {
    vi.mocked(signOut).mockRejectedValueOnce(new ApiError(401, "Already signed out"));
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("form", { name: "Sign in" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(clients[0].getQueryCache().getAll()).toHaveLength(0);
  });

  it("revalidates an account change in another tab", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    vi.mocked(fetchSession).mockResolvedValueOnce(bob);
    act(() => accountChanged?.());
    await screen.findByText("bob private task");
    expect(screen.queryByText("alice private task")).not.toBeInTheDocument();
    expect(clients[0].getQueryCache().getAll()).toHaveLength(0);
    expect(queriedUsers).toEqual([1, 2]);
  });

  it("silently revalidates on focus without remounting the same account", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    const resets = vi.mocked(resetApiSession).mock.calls.length;
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(fetchSession).toHaveBeenCalledTimes(2);
    expect(screen.queryByText("Checking session")).not.toBeInTheDocument();
    expect(screen.getByText("alice private task")).toBeInTheDocument();
    expect(resetApiSession).toHaveBeenCalledTimes(resets);
    expect(clients).toHaveLength(1);
    expect(queriedUsers).toEqual([1]);
  });

  it("switches account when focus finds a different session", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    vi.mocked(fetchSession).mockResolvedValueOnce(bob);
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    await screen.findByText("bob private task");
    expect(clients[0].getQueryCache().getAll()).toHaveLength(0);
    vi.mocked(fetchSession).mockResolvedValueOnce(anonymous);
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    await screen.findByRole("form", { name: "Sign in" });
  });

  it("keeps the current view when the focus check fails", async () => {
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByText("alice private task");
    vi.mocked(fetchSession).mockRejectedValueOnce(new Error("offline"));
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(screen.getByText("alice private task")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps business views closed when the initial session check fails", async () => {
    vi.mocked(fetchSession).mockRejectedValueOnce(new Error("offline"));
    render(<SessionProvider><Probe /></SessionProvider>);
    await screen.findByRole("alert");
    expect(clients).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByText("alice private task");
  });
});
