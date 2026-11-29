import { describe, expect, it } from "vitest";

import { dateKeyForInstant, localDateTimeToIso, minuteForInstant, startOfDayIso, toDateTimeInputValue } from "./timezone";

describe("time zone conversion", () => {
  it("keeps the instant while moving a meeting to the viewer's calendar day", () => {
    const meeting = "2026-09-21T04:00:00Z";
    expect(dateKeyForInstant(meeting, "Australia/Sydney")).toBe("2026-09-21");
    expect(dateKeyForInstant(meeting, "America/Los_Angeles")).toBe("2026-09-20");
    expect(minuteForInstant(meeting, "Australia/Sydney")).toBe(14 * 60);
    expect(toDateTimeInputValue(meeting, "America/Los_Angeles")).toBe("2026-09-20T21:00");
  });

  it("uses local midnight for calendar boundaries across daylight saving", () => {
    expect(startOfDayIso("2026-10-04", "Australia/Sydney")).toBe("2026-10-03T14:00:00Z");
    expect(startOfDayIso("2026-10-05", "Australia/Sydney")).toBe("2026-10-04T13:00:00Z");
  });

  it("rejects missing and repeated local times instead of silently choosing an instant", () => {
    expect(() => localDateTimeToIso("2026-10-04T02:30", "Australia/Sydney")).toThrow();
    expect(() => localDateTimeToIso("2026-04-05T02:30", "Australia/Sydney")).toThrow();
    expect(localDateTimeToIso("2026-09-21T14:00", "Australia/Sydney")).toBe("2026-09-21T04:00:00Z");
  });
});
