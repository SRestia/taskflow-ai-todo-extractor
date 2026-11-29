import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchDeletedTasks, restoreTask } from "../../lib/api";
import type { DeletedTask } from "../../types/api";
import { BinPage } from "./BinPage";

vi.mock("../../app/useTimeZone", () => ({ useTimeZone: () => ({ timeZone: "Australia/Sydney" }) }));
vi.mock("../../lib/api", () => ({ fetchDeletedTasks: vi.fn(), restoreTask: vi.fn() }));

const DAY = 86400000;
const task = (id: number, title: string, deletedAgo = 0, provider = "gmail"): DeletedTask => ({
  id, title, description: "", status: "dismissed", priority: "normal", ai_importance: "", due_at: "2026-10-26T06:00:00Z", due_date: null,
  starts_at: null, ends_at: null, assignee: "", confidence: 0.9, created_by_ai: true, user_modified: false, review_reasons: [],
  evidence: [{ id, provider, source_label: provider, permalink: "", excerpt: "", sender: null, account: null }], time_blocks: [], is_starred: id === 2,
  deleted_at: new Date(Date.now() - deletedAgo).toISOString(),
} as unknown as DeletedTask);

let client: QueryClient;
beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});
afterEach(() => { cleanup(); client.clear(); });
const mount = () => render(<QueryClientProvider client={client}><MemoryRouter><BinPage /></MemoryRouter></QueryClientProvider>);

describe("bin", () => {
  it("groups deleted tasks by when they were deleted and restores one", async () => {
    vi.mocked(fetchDeletedTasks)
      .mockResolvedValueOnce([task(2, "Update the slides"), task(1, "Pay invoice", 30 * DAY)])
      .mockResolvedValue([task(1, "Pay invoice", 30 * DAY)]);
    vi.mocked(restoreTask).mockResolvedValue(task(2, "Update the slides"));
    mount();
    const item = await screen.findByRole("listitem", { name: "Update the slides" });
    expect(screen.getByText("Today")).toBeInTheDocument();
    expect(screen.getByText("Earlier")).toBeInTheDocument();
    expect(screen.getByLabelText("Starred")).toBeInTheDocument();
    fireEvent.click(within(item).getByRole("button", { name: "Restore" }));
    await waitFor(() => expect(restoreTask).toHaveBeenCalledWith(2));
    await waitFor(() => expect(screen.queryByRole("listitem", { name: "Update the slides" })).not.toBeInTheDocument());
    expect(screen.getByRole("listitem", { name: "Pay invoice" })).toBeInTheDocument();
  });

  it("searches and filters by source", async () => {
    vi.mocked(fetchDeletedTasks).mockResolvedValue([task(3, "Update the slides", 0, "slack"), task(4, "Pay invoice", 0, "gmail")]);
    mount();
    await screen.findByRole("listitem", { name: "Pay invoice" });
    fireEvent.change(screen.getByPlaceholderText("Search deleted tasks"), { target: { value: "slides" } });
    expect(screen.queryByRole("listitem", { name: "Pay invoice" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("Search deleted tasks"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Filter by source"), { target: { value: "gmail" } });
    expect(screen.queryByRole("listitem", { name: "Update the slides" })).not.toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Pay invoice" })).toBeInTheDocument();
  });

  it("explains an empty bin and links back to the task views", async () => {
    vi.mocked(fetchDeletedTasks).mockResolvedValue([]);
    mount();
    expect(await screen.findByRole("heading", { name: "The bin is empty" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Go to Tasks/ })).toHaveAttribute("href", "/tasks");
  });

  it("keeps a task listed and shows why when restoring fails", async () => {
    vi.mocked(fetchDeletedTasks).mockResolvedValue([task(5, "Changed later")]);
    vi.mocked(restoreTask).mockRejectedValue(new Error("This task changed after deletion. Refresh before trying again."));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Restore" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("changed after deletion");
    expect(screen.getByRole("listitem", { name: "Changed later" })).toBeInTheDocument();
  });
});
