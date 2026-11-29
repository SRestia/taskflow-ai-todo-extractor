import { describe, expect, it } from "vitest";
import { findConflictDayKeys, findConflictIds } from "../../lib/calendarConflicts";
import type { TimeBlock } from "../../types/api";

function block(id: number, status: TimeBlock["task_status"] = "todo", start = "2026-09-21T04:00Z", end = "2026-09-21T05:00Z"): TimeBlock {
  return { id, task: id, starts_at: start, ends_at: end, task_status: status } as TimeBlock;
}

describe("Calendar conflict consistency", () => {
  it("ignores completed and dismissed appointments in the month and week indicators", () => {
    expect(findConflictDayKeys([block(1), block(2,"completed"), block(3,"dismissed")],"Australia/Sydney").size).toBe(0);
  });
  it("marks real overlaps, not adjacent ranges", () => {
    expect([...findConflictDayKeys([block(1),block(2)],"Australia/Sydney")]).toEqual(["2026-09-21"]);
    expect(findConflictDayKeys([block(1),block(2,"todo","2026-09-21T05:00Z","2026-09-21T06:00Z")],"Australia/Sydney").size).toBe(0);
  });
  it("marks only the overlap date of a cross-midnight appointment", () => {
    const items = [block(1,"todo","2026-09-21T13:00Z","2026-09-21T16:00Z"),block(2,"todo","2026-09-21T14:30Z","2026-09-21T15:00Z")];
    expect([...findConflictDayKeys(items,"Australia/Sydney")]).toEqual(["2026-09-22"]);
  });
  it("does not compare blocks of the same task as separate appointments", () => {
    expect(findConflictDayKeys([block(1),{...block(2),task:1}],"Australia/Sydney").size).toBe(0);
  });
  it("does not make due-only entries occupy a time interval", () => {
    const entries = [1,2].map((id) => ({id:`due-${id}`,taskId:id, group:"unscheduled",status:"todo",startsAt:null,endsAt:null}));
    expect(findConflictIds(entries as Parameters<typeof findConflictIds>[0]).size).toBe(0);
  });
});
