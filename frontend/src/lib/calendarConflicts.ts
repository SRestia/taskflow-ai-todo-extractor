import type { TaskStatus, TimeBlock } from "../types/api";
import { dateKeyForInstant } from "./timezone";

interface ConflictEntry {
  id: string;
  taskId: number;
  group: string;
  status: TaskStatus;
  startsAt: string | null;
  endsAt: string | null;
}

export function touchedDayKeys(start: string, end: string, timeZone: string): string[] {
  const first = dateKeyForInstant(start, timeZone);
  const last = dateKeyForInstant(new Date(new Date(end).getTime() - 1).toISOString(), timeZone);
  const keys: string[] = [];
  for (let day = new Date(`${first}T00:00:00Z`); day.toISOString().slice(0, 10) <= last && keys.length < 366; day.setUTCDate(day.getUTCDate() + 1)) keys.push(day.toISOString().slice(0, 10));
  return keys;
}

export function findConflictIds(entries: ConflictEntry[]) {
  const scheduled = entries.filter((entry) => entry.group === "scheduled" && entry.status !== "completed" && entry.status !== "dismissed" && entry.startsAt && entry.endsAt);
  const ids = new Set<string>();
  scheduled.forEach((entry, index) => {
    scheduled.slice(index + 1).forEach((other) => {
      if (entry.taskId !== other.taskId && new Date(entry.startsAt!).getTime() < new Date(other.endsAt!).getTime() && new Date(other.startsAt!).getTime() < new Date(entry.endsAt!).getTime()) {
        ids.add(entry.id); ids.add(other.id);
      }
    });
  });
  return ids;
}

export function findConflictDayKeys(blocks: TimeBlock[], timeZone: string) {
  const days = new Set<string>();
  const active = blocks.filter((block) => block.task_status !== "completed" && block.task_status !== "dismissed");
  active.forEach((block, index) => {
    active.slice(index + 1).forEach((other) => {
      const start = Math.max(new Date(block.starts_at).getTime(), new Date(other.starts_at).getTime());
      const end = Math.min(new Date(block.ends_at).getTime(), new Date(other.ends_at).getTime());
      if (block.task !== other.task && start < end) touchedDayKeys(new Date(start).toISOString(), new Date(end).toISOString(), timeZone).forEach((key) => days.add(key));
    });
  });
  return days;
}
