import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deleteTask, undoDeleteTask } from "../lib/api";
import { setLanguage } from "../lib/i18n";
import type { Task } from "../types/api";
import { TaskDeletionProvider } from "./TaskDeletionProvider";
import { useTaskDeletion } from "./taskDeletion";

vi.mock("../lib/api", () => ({ deleteTask: vi.fn(), undoDeleteTask: vi.fn() }));

const task: Task = {
  id: 1, title: "Submit report", description: "", status: "todo", is_starred: true, priority: "normal",
  due_at: null, due_date: "2026-10-25", starts_at: null, ends_at: null, time_interpretation: {},
  assignee: "", confidence: "0", created_by_ai: false, user_modified: false, review_reasons: [],
  completed_at: null, created_at: "2026-10-20T00:00Z", updated_at: "2026-10-20T00:00Z",
  evidence: [], source: null, meeting_url: "", duplicate_candidates: [],
};
let client: QueryClient;
function Actions() {
  const deletion = useTaskDeletion();
  return <>
    <button onClick={() => deletion.mutate(1)}>Delete first</button>
    <button onClick={() => deletion.mutate(2)}>Delete second</button>
    <Link to="/calendar">Calendar</Link>
    {deletion.isError ? <p role="alert">Deletion failed</p> : null}
  </>;
}
function tree(account = "first") {
  return <QueryClientProvider client={client}>
    <TaskDeletionProvider key={account}>
      <MemoryRouter><Routes><Route path="/" element={<Actions />} /><Route path="/calendar" element={<h1>Calendar page</h1>} /></Routes></MemoryRouter>
    </TaskDeletionProvider>
  </QueryClientProvider>;
}
async function click(name: string) {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name })); });
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
}
async function advance(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  setLanguage("en");
  client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  vi.mocked(deleteTask).mockImplementation(async (id) => ({ task: { ...task, id, title: id === 1 ? task.title : "Review slides", status: "dismissed" }, undo_token: `receipt-${id}` }));
  vi.mocked(undoDeleteTask).mockResolvedValue(task);
});
afterEach(() => { cleanup(); client.clear(); vi.useRealTimers(); setLanguage("en"); });

describe("delete undo notifications", () => {
  it("stacks consecutive deletes with independent eight-second lifetimes", async () => {
    render(tree());
    await click("Delete first");
    await advance(3000);
    await click("Delete second");
    expect(screen.getAllByRole("status")).toHaveLength(2);
    await advance(4999);
    expect(screen.getAllByRole("status")).toHaveLength(2);
    await advance(1);
    expect(screen.queryByText("Deleted task “Submit report”")).not.toBeInTheDocument();
    expect(screen.getByText("Deleted task “Review slides”")).toBeInTheDocument();
    await advance(3000);
    expect(screen.queryByRole("region", { name: "Deleted tasks" })).not.toBeInTheDocument();
  });

  it("pauses while hovered or keyboard focused and resumes the remaining time", async () => {
    render(tree());
    await click("Delete first");
    await advance(3000);
    const notification = screen.getByRole("status");
    fireEvent.mouseEnter(notification);
    await advance(12000);
    const undo = screen.getByRole("button", { name: "Undo" });
    fireEvent.focus(undo);
    fireEvent.mouseLeave(notification);
    await advance(12000);
    expect(notification).toBeInTheDocument();
    fireEvent.blur(undo, { relatedTarget: document.body });
    await advance(4999);
    expect(notification).toBeInTheDocument();
    await advance(1);
    expect(notification).not.toBeInTheDocument();
  });

  it("keeps the receipt through route navigation and language changes", async () => {
    render(tree());
    await click("Delete first");
    await advance(2000);
    fireEvent.click(screen.getByRole("link", { name: "Calendar" }));
    expect(screen.getByRole("heading", { name: "Calendar page" })).toBeInTheDocument();
    act(() => setLanguage("zh"));
    expect(screen.getByText("已删除任务「Submit report」")).toBeInTheDocument();
    await click("撤销");
    expect(undoDeleteTask).toHaveBeenCalledWith(1, "receipt-1");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("restores only the selected notification and invalidates every work view", async () => {
    for (const key of ["tasks", "calendar-range", "today-tasks", "imports", "import"]) client.setQueryData([key], []);
    render(tree());
    await click("Delete first");
    await click("Delete second");
    fireEvent.click(within(screen.getAllByRole("status")[0]).getByRole("button", { name: "Undo" }));
    await advance(0);
    expect(undoDeleteTask).toHaveBeenCalledWith(1, "receipt-1");
    expect(screen.getByText("Deleted task “Review slides”")).toBeInTheDocument();
    for (const key of ["tasks", "calendar-range", "today-tasks", "imports", "import"]) expect(client.getQueryState([key])?.isInvalidated).toBe(true);
  });

  it("prevents duplicate undo requests and expiration while restoration is pending", async () => {
    let resolve!: (task: Task) => void;
    vi.mocked(undoDeleteTask).mockReturnValue(new Promise((done) => { resolve = done; }));
    render(tree());
    await click("Delete first");
    const button = screen.getByRole("button", { name: "Undo" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(undoDeleteTask).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Restoring…" })).toBeDisabled();
    await advance(15000);
    expect(screen.getByRole("status")).toBeInTheDocument();
    await act(async () => resolve(task));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("keeps a failed undo available for retry without expiring", async () => {
    vi.mocked(undoDeleteTask).mockRejectedValueOnce(new Error("Offline")).mockResolvedValue(task);
    render(tree());
    await click("Delete first");
    await click("Undo");
    expect(screen.getByRole("alert")).toHaveTextContent("Could not restore");
    await advance(60000);
    await click("Retry undo");
    expect(undoDeleteTask).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("does not announce a failed deletion", async () => {
    vi.mocked(deleteTask).mockRejectedValue(new Error("Offline"));
    render(tree());
    await click("Delete first");
    expect(screen.getByRole("alert")).toHaveTextContent("Deletion failed");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("clears notifications when the authenticated account boundary remounts", async () => {
    const view = render(tree());
    await click("Delete first");
    view.rerender(tree("second"));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await advance(10000);
    expect(undoDeleteTask).not.toHaveBeenCalled();
  });
});
