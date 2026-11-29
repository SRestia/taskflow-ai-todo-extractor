import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TaskDeletionProvider } from "../../app/TaskDeletionProvider";
import { deleteTask, undoDeleteTask, updateTask } from "../../lib/api";
import type { Task } from "../../types/api";
import { MeetingReviewDialog } from "./MeetingReview";

vi.mock("../../lib/api", () => ({ deleteTask: vi.fn(), undoDeleteTask: vi.fn(), updateTask: vi.fn(), acknowledgeTaskReview: vi.fn() }));

const task: Task = {
  id: 3, title: "Team review", description: "", status: "needs_review", is_starred: false, priority: "normal",
  due_at: null, due_date: null, starts_at: null, ends_at: null, time_interpretation: {},
  assignee: "", confidence: "0", created_by_ai: false, user_modified: false, review_reasons: ["missing_meeting_end"],
  completed_at: null, created_at: "2026-10-20T00:00Z", updated_at: "2026-10-20T00:00Z",
  evidence: [], source: null, meeting_url: "", duplicate_candidates: [],
};
let client: QueryClient;
afterEach(() => { cleanup(); client.clear(); vi.clearAllMocks(); });

describe("meeting review deletion", () => {
  it("uses the shared undo receipt instead of a status-only update", async () => {
    client = new QueryClient();
    vi.mocked(deleteTask).mockResolvedValue({ task: { ...task, status: "dismissed" }, undo_token: "review-receipt" });
    vi.mocked(undoDeleteTask).mockResolvedValue(task);
    render(<QueryClientProvider client={client}><TaskDeletionProvider>
      <MeetingReviewDialog items={[{ task, overlaps: [] }]} timeZone="Australia/Sydney" onClose={vi.fn()} />
    </TaskDeletionProvider></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Delete Team review" }));
    expect(deleteTask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(deleteTask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete Team review" }));
    fireEvent.click(screen.getByRole("button", { name: /^Delete$/ }));
    expect(await screen.findByText("Deleted task “Team review”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(undoDeleteTask).toHaveBeenCalledWith(task.id, "review-receipt"));
    expect(updateTask).not.toHaveBeenCalled();
  });
});


it("shows UTC proposals in the planning zone and explains a weekday conflict", () => {
  client = new QueryClient();
  const reviewTask = { ...task, due_date: "2026-10-25", review_reasons: ["date_weekday_mismatch", "missing_meeting_time"],
    time_interpretation: { proposed_starts_at: "2026-10-24T15:00:00Z" } };
  render(<QueryClientProvider client={client}><TaskDeletionProvider>
    <MeetingReviewDialog items={[{ task: reviewTask, overlaps: [] }]} timeZone="Australia/Sydney" onClose={vi.fn()} />
  </TaskDeletionProvider></QueryClientProvider>);
  expect(screen.getByText("The source date and weekday disagree. Confirm the correct date.")).toBeInTheDocument();
  expect(screen.getByLabelText("Start")).toHaveValue("2026-10-25T02:00");
  expect(screen.getByLabelText("End")).toHaveValue("2026-10-25T03:00");
});
