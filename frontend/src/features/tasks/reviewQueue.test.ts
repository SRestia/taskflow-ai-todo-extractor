import { describe, expect, it } from "vitest";

import type { Task } from "../../types/api";
import { meetingsNeedingReview, proposedSlot } from "./reviewQueue";

const base: Task = {
  id: 1, title: "Meeting", description: "", status: "todo", is_starred: false, priority: "normal",
  due_at: null, due_date: null, starts_at: "2026-10-08T03:00:00Z", ends_at: "2026-10-08T04:00:00Z", time_interpretation: {},
  assignee: "", confidence: "0.9", created_by_ai: true, user_modified: false, review_reasons: [],
  completed_at: null, created_at: "2026-10-04T01:00:00Z", updated_at: "2026-10-04T01:00:00Z",
  evidence: [], source: null, meeting_url: "", duplicate_candidates: [],
};

describe("meetingsNeedingReview", () => {
  it("lists timed tasks that overlap or need review and meetings without a slot, never deadlines", () => {
    const overlapping = { ...base, id: 2, starts_at: "2026-10-08T03:30:00Z", ends_at: "2026-10-08T05:00:00Z" };
    const separate = { ...base, id: 3, starts_at: "2026-10-09T03:00:00Z", ends_at: "2026-10-09T04:00:00Z" };
    const reviewMeeting = { ...base, id: 4, status: "needs_review" as const, starts_at: "2026-10-10T03:00:00Z", ends_at: "2026-10-10T04:00:00Z", review_reasons: ["rest_time_conflict"] };
    const reviewDeadline = { ...base, id: 5, status: "needs_review" as const, starts_at: null, ends_at: null, due_date: "2026-10-10" };
    const finished = { ...base, id: 6, status: "completed" as const, starts_at: "2026-10-08T03:15:00Z", ends_at: "2026-10-08T03:45:00Z" };
    const unscheduledMeeting = { ...base, id: 7, status: "needs_review" as const, starts_at: null, ends_at: null, due_date: "2026-10-11", review_reasons: ["missing_meeting_end"],
      time_interpretation: { proposed_starts_at: "2026-10-10T23:00:00+00:00" } };
    const items = meetingsNeedingReview([base, overlapping, separate, reviewMeeting, reviewDeadline, finished, unscheduledMeeting]);
    expect(items.map((item) => item.task.id)).toEqual([1, 2, 4, 7]);
    expect(proposedSlot(unscheduledMeeting)).toEqual({ starts: "2026-10-10T23:00:00+00:00", ends: null });
    expect(proposedSlot(reviewDeadline)).toEqual({ starts: null, ends: null });
    expect(items[0].overlaps.map((task) => task.id)).toEqual([2]);
  });

  it("drops an overlap the user kept for that exact time", () => {
    const other = { ...base, id: 2 };
    const kept = new Set([`1|${base.starts_at}|${base.ends_at}`, `2|${base.starts_at}|${base.ends_at}`]);
    expect(meetingsNeedingReview([base, other], kept)).toEqual([]);
    expect(meetingsNeedingReview([{ ...base, ends_at: "2026-10-08T04:30:00Z" }, other], kept).map((item) => item.task.id)).toEqual([1]);
  });
});
