import { useSyncExternalStore } from "react";

import type { Task } from "../../types/api";

export type MeetingReviewItem = { task: Task; overlaps: Task[] };

// Overlaps the user chose to keep, per meeting time, on this device. A new time is reviewed again.
const KEPT_KEY = "taskflow-kept-overlaps";
const keptListeners = new Set<() => void>();
let kept = readKept();

function readKept(): string {
  try {
    return localStorage.getItem(KEPT_KEY) ?? "[]";
  } catch {
    return "[]";
  }
}

const keptId = (task: Pick<Task, "id" | "starts_at" | "ends_at">) => `${task.id}|${task.starts_at}|${task.ends_at}`;

export function keepOverlap(task: Pick<Task, "id" | "starts_at" | "ends_at">) {
  const ids = new Set<string>(JSON.parse(kept) as string[]);
  ids.add(keptId(task));
  kept = JSON.stringify([...ids].slice(-500));
  try {
    localStorage.setItem(KEPT_KEY, kept);
  } catch {
    // Without storage the choice lasts for this visit only.
  }
  keptListeners.forEach((listener) => listener());
}

export function useKeptOverlaps(): Set<string> {
  const value = useSyncExternalStore((listener) => { keptListeners.add(listener); return () => keptListeners.delete(listener); }, () => kept, () => "[]");
  return new Set(JSON.parse(value) as string[]);
}

// Reminders the user can accept with "Keep anyway"; they stay true after the time is confirmed.
export const ACKNOWLEDGEABLE_REASONS = new Set(["rest_time_conflict", "recurring_calendar_requires_review", "calendar_update_requires_review", "multi_day_calendar_requires_review"]);

// Reasons that mean "this is a meeting whose time slot is not settled yet".
const MEETING_TIME_REASONS = new Set(["missing_meeting_time", "missing_meeting_end", "missing_meeting_date", "invalid_meeting_range"]);

const open = (task: Task) => task.status !== "completed" && task.status !== "dismissed";

/**
 * Meetings to review: timed tasks that overlap another or need review, plus meetings
 * waiting for their time slot. Deadline-only tasks are not meetings and stay out.
 */
export function meetingsNeedingReview(tasks: Task[], keptOverlaps: Set<string> = new Set()): MeetingReviewItem[] {
  const timed = tasks.filter((task) => open(task) && task.starts_at && task.ends_at);
  const start = (task: Task) => Date.parse(task.starts_at!);
  const end = (task: Task) => Date.parse(task.ends_at!);
  const scheduled = timed
    .map((task) => ({ task, overlaps: timed.filter((other) => other.id !== task.id && start(task) < end(other) && start(other) < end(task)) }))
    .map((item) => (keptOverlaps.has(keptId(item.task)) ? { ...item, overlaps: [] } : item))
    .filter(({ task, overlaps }) => task.status === "needs_review" || overlaps.length > 0);
  const unscheduled = tasks
    .filter((task) => open(task) && task.status === "needs_review" && !(task.starts_at && task.ends_at)
      && task.review_reasons.some((reason) => MEETING_TIME_REASONS.has(reason)))
    .map((task) => ({ task, overlaps: [] as Task[] }));
  // Unscheduled meetings sort by their date when known, otherwise last.
  const when = ({ task }: MeetingReviewItem) => task.starts_at ? start(task) : task.due_date ? Date.parse(`${task.due_date}T00:00:00Z`) : Number.MAX_SAFE_INTEGER;
  return [...scheduled, ...unscheduled].sort((a, b) => when(a) - when(b));
}

/** Start and end to prefill: the scheduled slot, the start the message stated, or 09:00 on the known date. */
export function proposedSlot(task: Task): { starts: string | null; ends: string | null } {
  if (task.starts_at && task.ends_at) return { starts: task.starts_at, ends: task.ends_at };
  const stated = task.time_interpretation?.proposed_starts_at;
  if (typeof stated === "string" && !Number.isNaN(Date.parse(stated))) return { starts: stated, ends: null };
  return { starts: null, ends: null };
}
