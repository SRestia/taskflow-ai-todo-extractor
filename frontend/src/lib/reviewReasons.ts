import { currentLanguage } from "./i18n";

const zhLabels: Record<string, string> = {
  conflicting_time_statements: "同一事项的时间表述互相矛盾，且没有明确更正，请核对原文并确认时间。",
  date_weekday_mismatch: "来源中的日期与星期不一致，请确认正确的日期。",
  ambiguous_timezone: "请确认来源时区。",
  ambiguous_local_time: "该当地时间在夏令时切换期间出现两次，请确认 UTC 偏移。",
  nonexistent_local_time: "该当地时间在夏令时切换期间不存在，请选择其他时间。",
  missing_meeting_time: "请确认会议的开始和结束时间。",
  missing_meeting_date: "请确认会议日期。",
  missing_meeting_end: "请确认会议结束时间。",
  missing_due_date: "请确认截止日期。",
  invalid_meeting_range: "会议结束时间必须晚于开始时间，请确认两个时间。",
  invalid_calendar_time: "请确认日历邀请中无效的时间。",
  invalid_source_date: "来源中包含无效日期，请确认日期。",
  ambiguous_clock: "请确认该时间是上午还是下午。",
  ambiguous_relative_date: "请确认这个星期几指的是哪一天。",
  missing_reference_time: "来源没有参考时间，请确认日期。",
  multiple_time_candidates: "该事项找到多个时间，请确认正确的时间。",
  image_evidence: "这条任务是从图片里读出来的，请核对内容。",
  shared_time_uncertain: "这句话包含多个事项，请确认每个事项的时间。",
  recurring_calendar_requires_review: "重复邀请不会自动展开，请检查此事项。",
  calendar_update_requires_review: "邀请的更新和取消不会自动应用，请检查此事项。",
  multi_day_calendar_requires_review: "此全天事件跨越多天，请检查日期。",
  rest_time_conflict: "此会议与休息时间重叠。",
  possible_duplicate: "此任务可能已存在。",
};

export function reviewReasonLabel(reason: string): string {
  if (currentLanguage() === "zh" && zhLabels[reason]) return zhLabels[reason];
  const labels: Record<string, string> = {
    conflicting_time_statements: "This task has conflicting time statements without a clear correction. Review the source and confirm its time.",
    date_weekday_mismatch: "The source date and weekday disagree. Confirm the correct date.",
    ambiguous_timezone: "Confirm the source time zone.",
    ambiguous_local_time: "This local time occurs twice during daylight saving. Confirm the UTC offset.",
    nonexistent_local_time: "This local time does not exist during daylight saving. Choose another time.",
    missing_meeting_time: "Confirm the meeting start and end times.",
    missing_meeting_date: "Confirm the meeting date.",
    missing_meeting_end: "Confirm the meeting end time.",
    missing_due_date: "Confirm the deadline date.",
    invalid_meeting_range: "The meeting end must be after its start. Confirm both times.",
    invalid_calendar_time: "Confirm the invalid calendar invitation time.",
    invalid_source_date: "The source contains an invalid date. Confirm the date.",
    ambiguous_clock: "Confirm whether this time is AM or PM.",
    ambiguous_relative_date: "Confirm which date this weekday refers to.",
    missing_reference_time: "Confirm the date; the source has no reference time.",
    multiple_time_candidates: "Several times were found for this item. Confirm the correct time.",
    image_evidence: "This task was read from an image. Check the details.",
    shared_time_uncertain: "Multiple actions share this sentence. Confirm each action's time.",
    recurring_calendar_requires_review: "Recurring invitations are not expanded. Review this item.",
    calendar_update_requires_review: "Invitation updates and cancellations are not applied automatically. Review this item.",
    multi_day_calendar_requires_review: "This date-only event spans multiple days. Review its dates.",
    rest_time_conflict: "This meeting overlaps protected rest time.",
    possible_duplicate: "This task may already exist.",
  };
  return labels[reason] ?? reason.replaceAll("_", " ");
}
