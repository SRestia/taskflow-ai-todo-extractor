import { describe, expect, it } from "vitest";
import { clockLabel, compactTime, isOverdueTask, isPastTask, rangeLabel, scheduleLabel, sourceLink, sourceTimeZone, taskCount, zoneLabel } from "./taskDisplay";
import type { TaskEvidence } from "../types/api";

const start = "2026-10-08T03:00:00Z", end = "2026-10-08T04:00:00Z", zone = "Australia/Sydney";
const meeting = { starts_at: start, ends_at: end, due_at: null, due_date: null };
const due = { starts_at: null, ends_at: null, due_at: start, due_date: null };

describe("shared task presentation", () => {
  it("removes leading zeros and shares one PM suffix", () => {
    expect(clockLabel(start, zone)).toBe("2:00 PM");
    expect(rangeLabel(start, end, zone)).toBe("2:00 \u2013 3:00 PM");
    expect(rangeLabel(start, end, zone)).not.toContain("GMT");
  });
  it("keeps both AM/PM markers when crossing noon", () => {
    expect(rangeLabel("2026-10-08T00:00Z", "2026-10-08T02:00Z", zone)).toBe("11:00 AM \u2013 1:00 PM");
  });
  it("shows both dates for overnight meetings", () => {
    expect(rangeLabel("2026-10-08T12:00Z", "2026-10-08T14:00Z", zone)).toBe("Oct 8, 2026, 11:00 PM \u2013 Oct 9, 2026, 1:00 AM");
  });
  it("prefers regional timezone abbreviations and shows once in an ordinary range", () => {
    expect(zoneLabel(start, zone)).toBe("AEDT");
    expect(zoneLabel("2026-07-08T03:00Z", zone)).toBe("AEST");
    expect(zoneLabel(start, "Europe/London")).toBe("BST");
    expect(rangeLabel(start, end, zone, false, true)).toBe("2:00 \u2013 3:00 PM AEDT");
  });
  it("labels both endpoints when a repeated DST hour has different offsets", () => {
    expect(rangeLabel("2026-04-04T15:30Z", "2026-04-04T16:30Z", zone)).toBe("2:30 AM AEDT \u2013 2:30 AM AEST");
  });
  it("keeps deadlines, date-only and undated tasks distinct", () => {
    expect(scheduleLabel(due, zone)).toBe("Due 2:00 PM");
    expect(scheduleLabel({ ...due, due_at: null, due_date: "2026-10-08" }, "America/Los_Angeles")).toBe("Due Oct 8, 2026");
    expect(scheduleLabel({ ...due, due_at: null }, zone)).toBe("No exact time");
  });
  it("only exposes reliable different source zones, including after manual confirmation", () => {
    expect(sourceTimeZone({ ...meeting, time_interpretation: { source_timezone: zone } }, zone)).toBeNull();
    expect(sourceTimeZone({ ...meeting, time_interpretation: { source_timezone: "Europe/London", timezone_basis: "explicit" } }, zone)).toBe("Europe/London");
    expect(sourceTimeZone({ ...meeting, time_interpretation: { source_timezone: "US time", timezone_basis: "ambiguous" } }, zone)).toBeNull();
    expect(sourceTimeZone({ ...meeting, time_interpretation: { source_timezone: "Europe/London", timezone_basis: "user_confirmed", planning_timezone: zone } }, zone)).toBeNull();
    expect(sourceTimeZone({ ...meeting, time_interpretation: { source_timezone: "invalid" } }, zone)).toBeNull();
    expect(sourceTimeZone({ ...meeting, time_interpretation: { source_timezone: "UTC+08:00", timezone_basis: "explicit" } }, zone)).toBe("+08:00");
  });
  it("renders compact month times and singular counts", () => {
    expect(compactTime(start, zone)).toBe("2pm");
    expect(compactTime("2026-10-08T03:30Z", zone)).toBe("2:30pm");
    expect([0, 1, 2].map(taskCount)).toEqual(["0 tasks", "1 task", "2 tasks"]);
  });
  it("fades past meetings and completed work, but never unfinished exact deadlines", () => {
    const now = Date.parse("2026-10-09T04:00Z");
    expect(isPastTask(meeting, zone, now)).toBe(true);
    expect(isPastTask(due, zone, now)).toBe(false);
    expect(isOverdueTask(due, zone, now)).toBe(true);
    expect(isPastTask({ ...due, status: "completed" }, zone, now)).toBe(true);
    expect(isPastTask({ ...due, due_at: null }, zone, now)).toBe(false);
    expect(isPastTask({ ...due, due_at: null, due_date: "2026-10-09" }, zone, now)).toBe(false);
    expect(isPastTask({ ...due, due_at: null, due_date: "2026-10-08" }, zone, now)).toBe(true);
  });
  it("selects the source Gmail mailbox, not a browser account index", () => {
    const evidence = { provider: "gmail", permalink: "https://mail.google.com/mail/u/0/?authuser=wrong@example.test#all/abc", account: { email: "right@example.test" } } as TaskEvidence;
    const url = new URL(sourceLink(evidence)!);
    expect(url.pathname).toBe("/mail/");
    expect(url.searchParams.getAll("authuser")).toEqual(["right@example.test"]);
    expect(url.hash).toBe("#all/abc");
    expect(sourceLink({ ...evidence, account: undefined })).toBeNull();
    expect(sourceLink({ ...evidence, permalink: "javascript:alert(1)" })).toBeNull();
  });
});
