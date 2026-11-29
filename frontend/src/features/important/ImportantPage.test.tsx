import { TaskDeletionProvider } from "../../app/TaskDeletionProvider";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { deleteTask, undoDeleteTask, fetchTasks, patchTaskStatus, updateTask } from "../../lib/api";
import type { Task } from "../../types/api";
import { ImportantPage } from "./ImportantPage";

vi.mock("../../app/useTimeZone", () => ({ useTimeZone: () => ({ timeZone: "Australia/Sydney" }) }));
vi.mock("../../lib/api", () => ({ fetchTasks: vi.fn(), deleteTask: vi.fn(), undoDeleteTask: vi.fn(), updateTask: vi.fn(), patchTaskStatus: vi.fn(), createTask: vi.fn() }));

const task: Task = {
  id: 1, title: "Starred task", description: "", status: "todo", is_starred: true, priority: "normal",
  due_at: null, due_date: "2027-04-08", starts_at: null, ends_at: null, time_interpretation: {},
  assignee: "", confidence: "0", created_by_ai: false, user_modified: false, review_reasons: [],
  completed_at: null, created_at: "2026-10-20T00:00Z", updated_at: "2026-10-20T00:00Z",
  evidence: [], source: null, meeting_url: "", duplicate_candidates: [],
};
let tasks: Task[];
let client: QueryClient;
function mount() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<MemoryRouter><QueryClientProvider client={client}><TaskDeletionProvider><ImportantPage /></TaskDeletionProvider></QueryClientProvider></MemoryRouter>);
}
beforeEach(() => {
  vi.clearAllMocks();
  tasks = [task];
  vi.mocked(fetchTasks).mockImplementation(async () => tasks);
});
afterEach(() => { cleanup(); client.clear(); });

describe("Important page", () => {
  it("offers useful destinations when there are no starred tasks", async () => {
    tasks = [];
    mount();
    expect(await screen.findByRole("heading", { name: "No important tasks yet" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Calendar" })).toHaveAttribute("href", "/calendar");
    expect(screen.getByRole("link", { name: "Browse tasks" })).toHaveAttribute("href", "/tasks");
  });
  it("offers deletion undo and returns the starred task to Important", async () => {
    vi.mocked(deleteTask).mockImplementation(async () => {
      tasks = [];
      return { task: { ...task, status: "dismissed" }, undo_token: "important-receipt" };
    });
    vi.mocked(undoDeleteTask).mockImplementation(async () => { tasks = [task]; return task; });
    mount();
    await screen.findByText("Starred task");
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete task" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect(await screen.findByText("No important tasks yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Starred task")).toBeInTheDocument();
    expect(undoDeleteTask).toHaveBeenCalledWith(task.id, "important-receipt");
  });
  it("shows starred tasks across dates and keeps completed items", async () => {
    tasks = [task, { ...task, id: 2, title: "Past starred task", due_date: "2025-01-01", status: "completed" }];
    mount();
    expect(await screen.findByText("Starred task")).toBeInTheDocument();
    expect(screen.getByText("Past starred task")).toBeInTheDocument();
    expect(fetchTasks).toHaveBeenCalledWith({ is_starred: "true" });
    expect(screen.getAllByRole("img", { name: "Marked as important" })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Create task" })).not.toBeInTheDocument();
  });

  it("removes an unstarred item from this view without deleting the task", async () => {
    vi.mocked(updateTask).mockImplementation(async () => {
      tasks = [];
      return { ...task, is_starred: false };
    });
    mount();
    await screen.findByText("Starred task");
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove from important" }));
    expect(await screen.findByText("No important tasks yet")).toBeInTheDocument();
    expect(updateTask).toHaveBeenCalledWith(1, { is_starred: false });
    expect(patchTaskStatus).not.toHaveBeenCalled();
  });

  it("preserves the star and item when saving fails", async () => {
    vi.mocked(updateTask).mockRejectedValue(new Error("Offline"));
    mount();
    await screen.findByText("Starred task");
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove from important" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Offline"));
    expect(screen.getByText("Starred task")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from important" })).toHaveAttribute("aria-pressed", "true");
  });
});
