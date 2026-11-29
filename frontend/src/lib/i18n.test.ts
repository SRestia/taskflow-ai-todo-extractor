import { afterEach, describe, expect, it } from "vitest";

import { setLanguage, t } from "./i18n";
import { statusLabel } from "./styles";
import { scheduleLabel, taskCount } from "./taskDisplay";

const meeting = { starts_at: "2026-10-08T03:00:00Z", ends_at: "2026-10-08T04:00:00Z", due_at: null, due_date: null };

describe("language switching", () => {
  afterEach(() => setLanguage("en"));

  it("switches strings, shared labels and time formats together", () => {
    expect(t("Save", "保存")).toBe("Save");
    expect(scheduleLabel(meeting, "Australia/Sydney", true)).toBe("Oct 8, 2026, 2:00 – 3:00 PM");

    setLanguage("zh");
    expect(document.documentElement.lang).toBe("zh-CN");
    expect(localStorage.getItem("taskflow-language")).toBe("zh");
    expect(t("Save", "保存")).toBe("保存");
    expect(statusLabel.needs_review).toBe("待确认");
    expect(taskCount(3)).toBe("3 个任务");
    expect(scheduleLabel(meeting, "Australia/Sydney", true)).toBe("2026年10月8日 14:00 – 15:00");
    expect(scheduleLabel({ ...meeting, starts_at: null, ends_at: null }, "Australia/Sydney")).toBe("无具体时间");
  });
});
