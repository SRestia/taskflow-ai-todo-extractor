import { TaskDeletionProvider } from "../../app/TaskDeletionProvider";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { deleteTask, acknowledgeTaskReview, fetchImportantReminders, fetchTasks, patchTaskStatus, resolveDuplicateCandidate } from "../../lib/api";
import type { Task } from "../../types/api";
import { TasksPage } from "./TasksPage";

vi.mock("../../app/useTimeZone", () => ({ useTimeZone: () => ({ timeZone: "Australia/Sydney" }) }));
vi.mock("../../lib/api", () => ({ fetchTasks: vi.fn(), deleteTask: vi.fn(), undoDeleteTask: vi.fn(), patchTaskStatus: vi.fn(), resolveDuplicateCandidate: vi.fn(), acknowledgeTaskReview: vi.fn(), updateTask: vi.fn(), fetchImportantReminders: vi.fn() }));

function renderPage() {
  render(<QueryClientProvider client={client}><TaskDeletionProvider><MemoryRouter><TasksPage /></MemoryRouter></TaskDeletionProvider></QueryClientProvider>);
}
const task: Task = {
  id: 13, title: "Send budget", description: "Prepare budget", status: "todo", is_starred: false, priority: "normal",
  due_at: null, due_date: "2026-10-04", starts_at: null, ends_at: null, time_interpretation: {},
  assignee: "", confidence: "0.9", created_by_ai: true, user_modified: false, review_reasons: [],
  completed_at: null, created_at: "2026-10-04T01:00:00Z", updated_at: "2026-10-04T01:00:00Z",
  evidence: [], source: null, meeting_url: "", duplicate_candidates: [],
};
let client: QueryClient;
beforeEach(() => {
  vi.clearAllMocks();
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value: function () { this.setAttribute("open", ""); } });
  Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: function () { this.removeAttribute("open"); } });
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.mocked(fetchTasks).mockResolvedValue([task]);
  vi.mocked(fetchImportantReminders).mockResolvedValue([]);
});
afterEach(() => { cleanup(); client.clear(); vi.restoreAllMocks(); });

describe("task actions", () => {
  it("shows a failed update without changing the task, and refreshes related views", async () => {
    vi.mocked(patchTaskStatus).mockRejectedValue(new Error("Cannot update task"));
    client.setQueryData(["calendar-range", "October"], {});
    client.setQueryData(["today-tasks", "2026-10-04"], {});
    renderPage();
    fireEvent.change(await screen.findByLabelText("Status"), { target: { value: "completed" } });
    await screen.findByText(/Could not update task #13/);
    await waitFor(() => expect(screen.getByLabelText("Status")).toHaveValue("todo"));
    expect(client.getQueryState(["calendar-range", "October"])?.isInvalidated).toBe(true);
    expect(client.getQueryState(["today-tasks", "2026-10-04"])?.isInvalidated).toBe(true);
    expect(patchTaskStatus).toHaveBeenCalledWith(13, "completed");
  });
  it("deletes a task from the details panel only after confirmation", async () => {
    vi.mocked(deleteTask).mockResolvedValue({ task: { ...task, status: "dismissed" }, undo_token: "deleted-13" });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Delete task" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(deleteTask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete task" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteTask).toHaveBeenCalledWith(13));
    expect(await screen.findByText("Deleted task “Send budget”")).toBeInTheDocument();
  });
  it("selects a card from its empty space but leaves only the source text as a link", async () => {
    const evidence = { id: 1, raw_item: 11, excerpt: "Budget", provider: "gmail" as const, source_label: "Gmail", raw_item_subject: "Budget", permalink: "https://example.com/message", created_at: task.created_at };
    vi.mocked(fetchTasks).mockResolvedValue([{ ...task, evidence: [evidence] }, { ...task, id: 14, title: "Second task", evidence: [evidence] }]);
    renderPage();
    const card = (await screen.findByRole("button", { name: "Select task: Second task" })).closest("article")!;
    const link = card.querySelector("a")!;
    expect(link).toHaveClass("w-fit");
    fireEvent.click(card);
    await waitFor(() => expect(card).toHaveClass("ring-4"));
    expect(screen.getAllByRole("heading", { name: "Second task" })).toHaveLength(2);
  });
  it("offers keep-anyway only for reminders that confirming a time cannot clear", async () => {
    vi.mocked(acknowledgeTaskReview).mockResolvedValue({ ...task, status: "todo", review_reasons: [] });
    vi.mocked(fetchTasks).mockResolvedValue([{ ...task, status: "needs_review", review_reasons: ["rest_time_conflict"] }]);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "I know, keep it anyway" }));
    await waitFor(() => expect(acknowledgeTaskReview).toHaveBeenCalledWith(13));
    cleanup();
    vi.mocked(fetchTasks).mockResolvedValue([{ ...task, status: "needs_review", review_reasons: ["missing_meeting_end"] }]);
    renderPage();
    await screen.findByText("Confirm the meeting end time.");
    expect(screen.queryByRole("button", { name: "I know, keep it anyway" })).not.toBeInTheDocument();
  });
  it("does not leave a deleted task selected in the details panel", async () => {
    vi.mocked(fetchTasks).mockResolvedValue([{ ...task, status: "dismissed" }]);
    renderPage();
    await screen.findByText("Select a task");
    expect(screen.queryByText("Send budget")).not.toBeInTheDocument();
    expect(screen.getByText("No tasks match this view")).toBeInTheDocument();
  });
  it.each(["merge", "use_as_update"] as const)("sends the other task as the explicit target for %s", async (action) => {
    vi.mocked(resolveDuplicateCandidate).mockResolvedValue({ resolution: action, target_task: { ...task, id: 8 } });
    vi.mocked(fetchTasks).mockResolvedValue([{ ...task, duplicate_candidates: [{ id: 7, score: "0.9", reasons: ["same_title"], status: "pending", created_at: task.created_at, other_task: { id: 8, title: "Budget copy", status: "todo", priority: "normal", due_at: null, due_date: task.due_date, starts_at: null, ends_at: null } }] }]);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: action === "merge" ? "Merge into #8" : "Update #8" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog.textContent).toContain("Retain #8");
    expect(dialog.textContent).toContain("Archive #13");
    fireEvent.click(screen.getByRole("button", { name: action === "merge" ? "Confirm merge" : "Confirm update" }));
    await waitFor(() => expect(resolveDuplicateCandidate).toHaveBeenCalledWith(7, action, 8));
  });
  it("does not resolve when confirmation is cancelled", async () => {
    vi.mocked(fetchTasks).mockResolvedValue([{ ...task, duplicate_candidates: [{ id: 7, score: "0.9", reasons: [], status: "pending", created_at: task.created_at, other_task: { ...task, id: 8 } }] }]);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Merge into #8" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(resolveDuplicateCandidate).not.toHaveBeenCalled();
  });
  it("renders all source evidence after a merge", async () => {
    const evidence = { provider: "gmail" as const, source_label: "Gmail", raw_item_subject: "Invitation", permalink: "", created_at: task.created_at };
    vi.mocked(fetchTasks).mockResolvedValue([{ ...task, evidence: [{ ...evidence, id: 1, raw_item: 11, excerpt: "First invitation" }, { ...evidence, id: 2, raw_item: 12, excerpt: "Second invitation" }] }]);
    renderPage();
    await screen.findByText("Second invitation");
    expect(screen.getByText("First invitation")).toBeInTheDocument();
    expect(screen.getByTitle("Source #11")).toBeInTheDocument();
    expect(screen.getByTitle("Source #12")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { name: "Invitation" })).toHaveLength(2);
  });
  it("keeps a stale-resolution error visible after candidates refresh away", async () => {
    vi.mocked(fetchTasks).mockResolvedValueOnce([{ ...task, duplicate_candidates: [{ id: 7, score: "0.9", reasons: [], status: "pending", created_at: task.created_at, other_task: { ...task, id: 8 } }] }]).mockResolvedValue([task]);
    vi.mocked(resolveDuplicateCandidate).mockRejectedValue(new Error("Decision no longer available"));
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Merge into #8" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm merge" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Merge into #8" })).not.toBeInTheDocument());
    expect(screen.getByText("Decision no longer available")).toBeInTheDocument();
  });
});
