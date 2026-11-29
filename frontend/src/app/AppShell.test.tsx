import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fetchImports, fetchTimePreference, updateTimePreference } from "../lib/api";
import { deviceTimeZone } from "../lib/timezone";
import { AppShell } from "./AppShell";

vi.mock("./session", () => ({ useSession: () => ({ user: { id: 1, username: "test-user" }, logout: vi.fn() }) }));
vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return { ...actual, fetchImports: vi.fn(), fetchTimePreference: vi.fn(), updateTimePreference: vi.fn() };
});

function renderShell() {
  const router = createMemoryRouter([{ path: "/", element: <AppShell /> }], { initialEntries: ["/"] });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

describe("AppShell", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(fetchImports).mockResolvedValue([]);
    vi.mocked(fetchTimePreference).mockResolvedValue({ timezone: deviceTimeZone(), configured: true, auto_timezone: false, rest_schedule_review_required: false });
  });

  it("renders primary navigation", () => {
    renderShell();
    expect(screen.getByRole("link", { name: /tasks/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /important/i })).toHaveAttribute("href", "/important");
    expect(screen.getByRole("link", { name: /calendar/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /connections/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^manual$/i })).toHaveAttribute("href", "/manual");
  });

  it("attempts an automatic time zone update only once when it fails", async () => {
    const stale = deviceTimeZone() === "UTC" ? "Asia/Tokyo" : "UTC";
    vi.mocked(fetchTimePreference).mockResolvedValue({ timezone: stale, configured: true, auto_timezone: true, rest_schedule_review_required: false });
    vi.mocked(updateTimePreference).mockRejectedValue(new Error("offline"));
    renderShell();
    await waitFor(() => expect(updateTimePreference).toHaveBeenCalledTimes(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(updateTimePreference).toHaveBeenCalledTimes(1);
    expect(vi.mocked(updateTimePreference).mock.calls[0][0]).toEqual({ timezone: deviceTimeZone(), auto_timezone: true });
  });
});
