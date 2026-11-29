import { TaskDeletionProvider } from "../../app/TaskDeletionProvider";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CalendarPage } from "./CalendarPage";
import { deleteTask, undoDeleteTask, fetchCalendar, fetchImportantReminders, fetchTodayTasks, updateTask } from "../../lib/api";
import type { Task, TimeBlock, TodayTaskPayload } from "../../types/api";

vi.mock("../../app/useTimeZone", () => ({ useTimeZone: () => ({ timeZone: "Australia/Sydney" }) }));
vi.mock("../../lib/api", () => ({ fetchCalendar: vi.fn(), deleteTask: vi.fn(), undoDeleteTask: vi.fn(), fetchTodayTasks: vi.fn(), createTask: vi.fn(), patchTaskStatus: vi.fn(), updateTask: vi.fn(), fetchImportantReminders: vi.fn() }));
let client: QueryClient;
const task: Task = { id: 1, title: "Deadline", description: "", status: "todo", is_starred: false, priority: "normal", starts_at: null, ends_at: null, due_at: "2026-10-08T06:00Z", due_date: null, time_interpretation: {}, assignee: "", confidence: "0.8", created_by_ai: false, user_modified: false, review_reasons: [], completed_at: null, created_at: "2026-10-05T00:00Z", updated_at: "2026-10-05T00:00Z", evidence: [], source: null, meeting_url: "", duplicate_candidates: [] };
const block: TimeBlock = { id: 2, kind: "time_block", task: 2, title: "Meeting", priority: "normal", starts_at: "2026-10-08T03:00Z", ends_at: "2026-10-08T04:00Z", status: "scheduled", task_status: "needs_review", task_description: "", task_confidence: "0.7", task_source: null, evidence_excerpt: "", meeting_url: "", rest_conflict: true, rest_conflict_labels: ["Lunch"], task_review_reasons: ["rest_time_conflict", "possible_duplicate"], task_time_interpretation: {}, task_created_by_ai: false };
const empty: TodayTaskPayload = { date: "2026-10-08", timezone: "Australia/Sydney", scheduled: [], unscheduled: [], overdue: [], needs_review: [], completed: [] };
beforeEach(() => {
  vi.clearAllMocks(); vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(new Date("2026-10-05T00:00Z"));
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.mocked(fetchCalendar).mockResolvedValue({ events: [], time_blocks: [block], due_tasks: [task] });
  vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, scheduled: [block] });
  vi.mocked(fetchImportantReminders).mockResolvedValue([]);
});
afterEach(() => { cleanup(); client.clear(); vi.useRealTimers(); });
async function openDay() {
  render(<QueryClientProvider client={client}><TaskDeletionProvider><MemoryRouter><CalendarPage /></MemoryRouter></TaskDeletionProvider></QueryClientProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Select 2026-10-08" }));
  await screen.findByRole("heading", { name: "Thursday, October 8" });
  const day = screen.getByRole("heading", { name: "Thursday, October 8" }).closest("aside")!;
  await waitFor(() => expect(within(day).queryByText(/Loading day list/)).not.toBeInTheDocument());
  return day;
}
describe("calendar task display", () => {
  it("groups deadlines at the same instant without hiding their tasks or merging nearby deadlines", async () => {
    const second = { ...task, id: 4, title: "Second report", due_at: "2026-10-08T17:00:00+11:00" };
    const later = { ...task, id: 5, title: "Later deadline", due_at: "2026-10-08T07:00Z" };
    vi.mocked(fetchCalendar).mockResolvedValue({ events: [], time_blocks: [], due_tasks: [task, second, later] });
    vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, unscheduled: [task, second, later] });
    const day = await openDay();
    fireEvent.click(screen.getByRole("button", { name: "Week" }));
    const group = await screen.findByRole("button", { name: /2 tasks due/ });
    expect(group).toHaveTextContent("Due 5:00 PM");
    expect(group.title).toContain("Deadline");
    expect(group.title).toContain("Second report");
    expect(screen.getByRole("button", { name: /Later deadline.*Due 6:00 PM/ })).toBeInTheDocument();
    fireEvent.click(group);
    expect(within(day).getByText("Deadline")).toBeInTheDocument();
    expect(within(day).getByText("Second report")).toBeInTheDocument();
    expect(within(day).getByText("Later deadline")).toBeInTheDocument();
  });

  it("deletes a Day List meeting and offers undo that restores its original interval", async () => {
    vi.mocked(deleteTask).mockImplementation(async () => {
      vi.mocked(fetchTodayTasks).mockResolvedValue(empty);
      return { task: { ...task, id: block.task, title: block.title, status: "dismissed" }, undo_token: "day-list-receipt" };
    });
    vi.mocked(undoDeleteTask).mockImplementation(async () => {
      vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, scheduled: [block] });
      return { ...task, id: block.task, starts_at: block.starts_at, ends_at: block.ends_at };
    });
    const day = await openDay();
    fireEvent.click(within(day).getByRole("button", { name: "More actions" }));
    fireEvent.click(within(day).getByRole("button", { name: "Delete task" }));
    fireEvent.click(within(day).getByRole("button", { name: "Confirm delete" }));
    expect(await screen.findByText("Deleted task “Meeting”")).toBeInTheDocument();
    await waitFor(() => expect(within(day).queryByText("Meeting")).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await within(day).findByText("2:00 – 3:00 PM")).toBeInTheDocument();
    expect(undoDeleteTask).toHaveBeenCalledWith(block.task, "day-list-receipt");
  });
  it("stars a scheduled task from the same action rail as edit and delete", async () => {
    vi.mocked(updateTask).mockImplementation(async () => {
      vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, scheduled: [{ ...block, task_is_starred: true }] });
      return { ...task, id: block.task, is_starred: true };
    });
    const day = await openDay();
    fireEvent.click(within(day).getByRole("button", { name: "More actions" }));
    const star = within(day).getByRole("button", { name: "Mark as important" });
    expect(star.parentElement).toContainElement(within(day).getByRole("button", { name: "Edit task" }));
    expect(star.parentElement).toContainElement(within(day).getByRole("button", { name: "Delete task" }));
    fireEvent.click(star);
    await waitFor(() => expect(updateTask).toHaveBeenCalledWith(block.task, { is_starred: true }));
    expect(await within(day).findByRole("img", { name: "Marked as important" })).toBeInTheDocument();
  });

  it("asks for a second tap before deleting from the day panel", async () => {
    vi.mocked(deleteTask).mockResolvedValue({ task: { ...task, id: block.task, status: "dismissed" }, undo_token: "confirmed-receipt" });
    const day = await openDay();
    fireEvent.click(within(day).getByRole("button", { name: "More actions" }));
    fireEvent.click(within(day).getByRole("button", { name: "Delete task" }));
    expect(deleteTask).not.toHaveBeenCalled();
    fireEvent.click(within(day).getByRole("button", { name: "Confirm delete" }));
    await waitFor(() => expect(deleteTask).toHaveBeenCalledWith(block.task));
  });

  it("saves a star set in the task editor", async () => {
    vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, unscheduled: [task] });
    vi.mocked(updateTask).mockResolvedValue({ ...task, is_starred: true });
    const day = await openDay();
    fireEvent.click(within(day).getByRole("button", { name: "More actions" }));
    fireEvent.click(within(day).getByRole("button", { name: "Edit task" }));
    fireEvent.click(screen.getByRole("button", { name: "Important" }));
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(updateTask).toHaveBeenCalledWith(task.id, expect.objectContaining({ is_starred: true })));
  });

  it("does not save an automatic urgent label as a permanent priority when editing a task", async () => {
    vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, scheduled: [], unscheduled: [{ ...task, priority: "urgent" }] });
    vi.mocked(updateTask).mockResolvedValue(task);
    const day = await openDay();
    fireEvent.click(within(day).getByRole("button", { name: "Edit task" }));
    expect(screen.getByText("Priority updates automatically from the deadline and AI importance assessment.")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(updateTask).toHaveBeenCalled());
    expect(vi.mocked(updateTask).mock.calls[0][1]).not.toHaveProperty("priority");
  });
  it("shows one task, compact month times, and review even for a scheduled rest conflict", async () => {
    const day = await openDay();
    expect(within(day).getByText("1 task")).toBeInTheDocument();
    expect(within(day).getByText("2:00 \u2013 3:00 PM")).toBeInTheDocument();
    expect(within(day).getByText("Needs review")).toBeInTheDocument();
    expect(within(day).getByText("Rest time conflict")).toBeInTheDocument();
    expect(within(day).queryByText("normal")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Select 2026-10-08" })).toHaveTextContent("2pm Meeting");
    expect(screen.getByRole("button", { name: "Select 2026-10-08" })).toHaveTextContent("Due 5pm Deadline");
  });
  it("preserves meeting ranges for completed tasks and deadline icons for exact due times", async () => {
    vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, scheduled: [], unscheduled: [task], completed: [{ ...task, id: 3, title: "Completed meeting", status: "completed", due_at: null, starts_at: block.starts_at, ends_at: block.ends_at }] });
    const day = await openDay();
    expect(within(day).getByText("Due 5:00 PM")).toBeInTheDocument();
    expect(within(day).getByText("2:00 \u2013 3:00 PM")).toBeInTheDocument();
    expect(day.querySelector(".lucide-flag")).not.toBeNull();
    expect(day.querySelector(".lucide-clock3")).not.toBeNull();
    expect(within(day).queryByText("Needs review")).not.toBeInTheDocument();
  });
  it("keeps high and urgent but does not show normal", async () => {
    vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, unscheduled: [task, { ...task, id: 3, title: "High task", priority: "high" }, { ...task, id: 4, title: "Urgent task", priority: "urgent" }] });
    const day = await openDay();
    expect(within(day).getByText("high")).toBeInTheDocument();
    expect(within(day).getByText("urgent")).toBeInTheDocument();
    expect(within(day).queryByText("normal")).not.toBeInTheDocument();
  });
  it("reveals row actions with a visible toggle instead of only a swipe", async () => {
    const day = await openDay();
    const edit = within(day).getByRole("button", { name: "Edit task" });
    expect(edit).toHaveAttribute("tabindex", "-1");
    const toggle = within(day).getByRole("button", { name: "More actions" });
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(edit).not.toHaveAttribute("tabindex");
    expect(day.querySelector("article")).toHaveClass("-translate-x-36");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });
  it("removes the review badge when refreshed backend status is confirmed", async () => {
    const day = await openDay();
    expect(within(day).getByText("Needs review")).toBeInTheDocument();
    vi.mocked(fetchTodayTasks).mockResolvedValue({ ...empty, scheduled: [{ ...block, task_status: "todo", task_review_reasons: [], rest_conflict: false }] });
    await client.invalidateQueries({ queryKey: ["today-tasks"] });
    await waitFor(() => expect(within(day).queryByText("Needs review")).not.toBeInTheDocument());
  });
});
