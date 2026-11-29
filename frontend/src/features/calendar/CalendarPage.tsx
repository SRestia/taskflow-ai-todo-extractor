import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, CalendarRange, ChevronLeft, ChevronRight, Clock3, Coffee, Flag } from "lucide-react";
import type { RefObject } from "react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { TaskListPanel } from "../tasks/TaskListPanel";
import { ImportantReminderStrip } from "../tasks/ImportantReminderStrip";
import { Bi } from "../../components/Bilingual";
import { ErrorState, LoadingState } from "../../components/StateViews";
import { compactTime, isPastTask, scheduleLabel, sourceTimeZone } from "../../lib/taskDisplay";
import { findConflictDayKeys, touchedDayKeys } from "../../lib/calendarConflicts";
import { useTimeZone } from "../../app/useTimeZone";
import { currentLanguage, dateLocale, t } from "../../lib/i18n";
import { fetchCalendar, fetchTodayTasks } from "../../lib/api";
import { priorityClass } from "../../lib/styles";
import { dateKeyForInstant, minuteForInstant, startOfDayIso, todayKey } from "../../lib/timezone";
import type { CalendarEvent, Task, TimeBlock } from "../../types/api";

// English keeps the US month-day order the calendar was designed (and tested) with.
const displayLocale = () => (currentLanguage() === "zh" ? dateLocale() : "en-US");
const dayNames = () => (currentLanguage() === "zh" ? ["日", "一", "二", "三", "四", "五", "六"] : ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]);
const hours = Array.from({ length: 24 }, (_, hour) => hour);
const HOUR_HEIGHT = 56;
const MIN_WEEK_CARD_HEIGHT = 52;
type ViewMode = "month" | "week";

type MonthItem = {
  id: string;
  dateKey: string;
  title: string;
  style: string;
  sortKey: string;
};

type WeekItem = {
  deadlineTitles?: string[];
  timeInterpretation?: Record<string, unknown>;
  id: string;
  dateKey: string;
  title: string;
  startsAt: string;
  endsAt: string | null;
  style: string;
  kind: "event" | "time_block" | "deadline";
  completed: boolean;
};

type PositionedWeekItem = WeekItem & {
  startMinute: number;
  endMinute: number;
  lane: number;
  laneCount: number;
};


export function CalendarPage() {
  const { timeZone } = useTimeZone();
  const navigate = useNavigate();
  const [anchor, setAnchor] = useState(() => startOfMonth(parseDateKey(todayKey(timeZone))));
  const [selectedDate, setSelectedDate] = useState(() => todayKey(timeZone));
  const [viewMode, setViewMode] = useState<ViewMode>("month");
  const calendarRange = useMemo(() => (viewMode === "month" ? buildMonthRange(anchor, timeZone) : buildWeekRange(anchor, timeZone)), [anchor, viewMode, timeZone]);
  const calendarQuery = useQuery({
    queryKey: ["calendar-range", viewMode, calendarRange.startKey, calendarRange.endKey, timeZone],
    queryFn: () => fetchCalendar(calendarRange.startIso, calendarRange.endIso, timeZone),
    refetchInterval: 60000,
    placeholderData: keepPreviousData,
  });
  const todayQuery = useQuery({
    queryKey: ["today-tasks", selectedDate, timeZone],
    queryFn: () => fetchTodayTasks(selectedDate, timeZone),
    refetchInterval: 60000,
  });

  if (calendarQuery.isLoading) return <LoadingState label={t("Loading calendar", "正在加载日历")} />;
  if (calendarQuery.isError) return <ErrorState message={calendarQuery.error.message} onRetry={() => void calendarQuery.refetch()} />;

  const itemsByDay = groupMonthItems(
    calendarQuery.data?.events ?? [],
    calendarQuery.data?.time_blocks ?? [],
    calendarQuery.data?.due_tasks ?? [],
    timeZone,
  );
  const conflictDayKeys = findConflictDayKeys(calendarQuery.data?.time_blocks ?? [], timeZone);
  const restConflictDayKeys = findRestConflictDayKeys(calendarQuery.data?.time_blocks ?? [], timeZone);

  return (
    <>
    <ImportantReminderStrip onOpen={(id) => navigate(`/tasks?task=${id}`)} />
    <section
      className={[
        "grid min-h-[calc(var(--screen)-232px)] gap-5",
        // On wide screens the month fills exactly one screen; content never stretches it.
        viewMode === "month" ? "xl:h-[max(calc(var(--screen)-232px),640px)] xl:grid-cols-[minmax(0,1fr)_380px] xl:grid-rows-[minmax(0,1fr)]" : "grid-cols-1",
      ].join(" ")}
    >
      <div className="surface flex min-h-0 min-w-0 flex-col rounded-lg p-5">
        <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="eyebrow flex items-center gap-1.5">
              <CalendarRange className="h-3.5 w-3.5" aria-hidden />
              <span>{viewMode === "month" ? <Bi en="Month view" zh="月视图" /> : <Bi en="Week view" zh="周视图" />} · {timeZone}</span>
            </div>
            <h2 className="display mt-2 text-[28px] leading-[1.08]">{viewMode === "month" ? formatMonth(anchor) : formatWeekTitle(calendarRange.days)}</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="segmented grid-cols-2">
              <button
                className={["segment", viewMode === "month" ? "segment-active" : ""].join(" ")}
                type="button"
                onClick={() => {
                  setViewMode("month");
                  setAnchor(startOfMonth(parseDateKey(selectedDate)));
                }}
              >
                {t("Month", "月")}
              </button>
              <button
                className={["segment", viewMode === "week" ? "segment-active" : ""].join(" ")}
                type="button"
                onClick={() => {
                  setViewMode("week");
                  setAnchor(startOfWeek(parseDateKey(selectedDate)));
                }}
              >
                {t("Week", "周")}
              </button>
            </div>
            <button className="icon-button" type="button" onClick={() => shiftPeriod(anchor, setAnchor, viewMode, -1)} aria-label={t("Previous period", "上一个周期")}>
              <ChevronLeft className="h-4 w-4" aria-hidden />
            </button>
            <button
              className="secondary-button"
              type="button"
              onClick={() => {
                const now = parseDateKey(todayKey(timeZone));
                setAnchor(viewMode === "month" ? startOfMonth(now) : startOfWeek(now));
                setSelectedDate(todayKey(timeZone));
              }}
            >
              {t("Today", "今天")}
            </button>
            <button className="icon-button" type="button" onClick={() => shiftPeriod(anchor, setAnchor, viewMode, 1)} aria-label={t("Next period", "下一个周期")}>
              <ChevronRight className="h-4 w-4" aria-hidden />
            </button>
          </div>
        </div>

        {viewMode === "month" ? (
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="eyebrow grid grid-cols-7 border-b border-line text-center text-[11px]">
              {dayNames().map((day) => (
                <div key={day} className="py-2">
                  {day}
                </div>
              ))}
            </div>

            <div className="grid flex-1 auto-rows-[minmax(0,1fr)] grid-cols-7 overflow-hidden rounded-b-md border border-t-0 border-line">
              {calendarRange.days.map((day) => (
                <MonthCell
                  key={day.key}
                  day={day}
                  items={itemsByDay.get(day.key) ?? []}
                  hasConflict={conflictDayKeys.has(day.key)}
                  hasRestConflict={restConflictDayKeys.has(day.key)}
                  selected={selectedDate === day.key}
                  currentMonth={day.date.getUTCMonth() === anchor.getUTCMonth()}
                  today={todayKey(timeZone)}
                  onSelect={() => setSelectedDate(day.key)}
                />
              ))}
            </div>
          </div>
        ) : (
          <WeekTimeline
            days={calendarRange.days}
            events={calendarQuery.data?.events ?? []}
            blocks={calendarQuery.data?.time_blocks ?? []}
            dueTasks={calendarQuery.data?.due_tasks ?? []}
            selectedDate={selectedDate}
            conflictDayKeys={conflictDayKeys}
            restConflictDayKeys={restConflictDayKeys}
            onSelectDate={setSelectedDate}
            timeZone={timeZone}
          />
        )}
      </div>

      <TaskListPanel constrainHeight={viewMode === "month"} date={selectedDate} timeZone={timeZone} payload={todayQuery.data} isLoading={todayQuery.isLoading} error={todayQuery.error} onRetry={() => void todayQuery.refetch()} />
    </section>
    </>
  );
}

function MonthCell({
  day,
  items,
  hasConflict,
  hasRestConflict,
  selected,
  currentMonth,
  today,
  onSelect,
}: {
  day: { date: Date; key: string };
  items: MonthItem[];
  hasConflict: boolean;
  hasRestConflict: boolean;
  selected: boolean;
  currentMonth: boolean;
  today: string;
  onSelect: () => void;
}) {
  const isToday = day.key === today;
  const [listRef, fit] = useFittingRows();
  // Show only whole rows; when some do not fit, the last row becomes "+N more".
  const preview = items.slice(0, items.length > fit ? Math.max(fit - 1, 0) : items.length);

  return (
    <button
      type="button"
      onClick={onSelect}
      aria-label={t(`Select ${day.key}`, `选择 ${day.key}`)}
      className={[
        "flex w-full flex-col items-stretch justify-start border-r border-t p-1 text-left align-top transition last:border-r-0 hover:bg-mist/70 sm:p-2",
        "h-full min-h-[80px] overflow-hidden",
        currentMonth ? "bg-cloud" : "bg-paper/70 text-steel",
        hasConflict ? "border-berry/30 bg-berry/5 shadow-[inset_4px_0_0_rgba(225,29,72,0.9)]" : hasRestConflict ? "border-saffron/40 bg-saffron/10/70 shadow-[inset_4px_0_0_rgba(217,119,6,0.9)]" : "border-line",
        selected ? "ring-1 ring-inset ring-ink/60" : "",
      ].join(" ")}
    >
      <div className="mb-2 flex h-14 flex-col items-start justify-between sm:h-7 sm:flex-row">
        <span
          className={[
            "grid h-5 min-w-5 place-items-center rounded-full px-1 text-xs font-semibold sm:h-7 sm:min-w-7 sm:text-sm",
            isToday ? "bg-ink text-paper" : currentMonth ? "text-ink" : "text-faint",
          ].join(" ")}
        >
          {day.date.getUTCDate()}
        </span>
        <span className="flex flex-col items-start gap-1 sm:flex-row sm:items-center">
          {hasConflict ? (
            <span className="grid h-4 w-4 place-items-center rounded-full bg-berry text-paper shadow-soft sm:h-6 sm:w-6 sm:ring-2 sm:ring-white" title={t("Time conflict", "时间冲突")} aria-label={t("Time conflict", "时间冲突")}>
              <AlertTriangle className="h-3 w-3 sm:h-4 sm:w-4" aria-hidden />
            </span>
          ) : null}
          {hasRestConflict ? (
            <span className="grid h-4 w-4 place-items-center rounded-full bg-saffron text-paper shadow-soft sm:h-6 sm:w-6 sm:ring-2 sm:ring-white" title={t("Rest time conflict", "休息时间冲突")} aria-label={t("Rest time conflict", "休息时间冲突")}>
              <Coffee className="h-3 w-3 sm:h-4 sm:w-4" aria-hidden />
            </span>
          ) : null}
          {items.length && !hasConflict && !hasRestConflict ? <span className="hidden text-[12.5px] font-medium text-steel sm:inline">{items.length}</span> : null}
        </span>
      </div>
      <div ref={listRef} className="min-h-0 flex-1 space-y-1 overflow-hidden">
        {preview.map((item) => (
          <div key={item.id} data-row title={item.title} className={["truncate rounded border px-1.5 py-0.5 text-xs font-medium", item.style].join(" ")}>
            {item.title}
          </div>
        ))}
        {items.length > preview.length ? <div className="px-1 text-[12.5px] font-medium text-steel">{t(`+${items.length - preview.length} more`, `另有 ${items.length - preview.length} 项`)}</div> : null}
      </div>
    </button>
  );
}

/** How many task rows fit in a month cell's list; 4 when it cannot be measured. */
function useFittingRows(): [RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const rowHeight = useRef(22);
  const [fit, setFit] = useState(4);
  useLayoutEffect(() => {
    const list = ref.current;
    if (!list || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const row = list.querySelector<HTMLElement>("[data-row]");
      if (row?.offsetHeight) rowHeight.current = row.offsetHeight;
      const gap = 4;
      setFit(Math.max(1, Math.floor((list.clientHeight + gap) / (rowHeight.current + gap))));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    return () => observer.disconnect();
  }, []);
  return [ref, fit];
}

function WeekTimeline({
  days,
  events,
  blocks,
  dueTasks,
  selectedDate,
  conflictDayKeys,
  restConflictDayKeys,
  onSelectDate,
  timeZone,
}: {
  days: { date: Date; key: string }[];
  events: CalendarEvent[];
  blocks: TimeBlock[];
  dueTasks: Task[];
  selectedDate: string;
  conflictDayKeys: Set<string>;
  restConflictDayKeys: Set<string>;
  onSelectDate: (dateKey: string) => void;
  timeZone: string;
}) {
  const items = buildWeekItems(events, blocks, dueTasks, timeZone);
  const timelineHeight = hours.length * HOUR_HEIGHT;
  const timelineRef = useRef<HTMLDivElement>(null);
  const earliestMinute = items.length
    ? Math.min(...items.map((item) => {
        return minuteForInstant(item.startsAt, timeZone);
      }))
    : 8 * 60;
  const weekKey = days[0]?.key ?? "";

  useEffect(() => {
    if (!timelineRef.current) return;
    timelineRef.current.scrollTop = Math.max(0, (earliestMinute / 60) * HOUR_HEIGHT - HOUR_HEIGHT);
  }, [earliestMinute, weekKey]);

  return (
    <div ref={timelineRef} className="max-h-[680px] overflow-auto rounded-lg border border-line bg-cloud">
      <div className="min-w-[840px]">
        <div className="sticky top-0 z-30 grid grid-cols-[4.5rem_repeat(7,minmax(0,1fr))] border-b border-line bg-cloud shadow-sm">
          <div className="sticky left-0 z-40 grid min-h-14 place-items-center border-r border-line bg-paper text-[11px] uppercase tracking-[0.09em] text-faint">{t("Time", "时间")}</div>
          {days.map((day) => {
            const isToday = day.key === todayKey(timeZone);
            const dateOnly = dueTasks.filter((task) => task.due_date === day.key);
            return (
              <button
                key={day.key}
                type="button"
                className={[
                  "flex min-h-14 flex-col items-center justify-center gap-1 border-r border-line px-2 text-sm transition last:border-r-0 hover:bg-mist",
                  selectedDate === day.key ? "bg-ink/5 text-ink" : "text-steel",
                ].join(" ")}
                onClick={() => onSelectDate(day.key)}
              >
                <span className="flex items-center gap-1 text-[11px] uppercase tracking-[0.09em]">{dayNames()[day.date.getUTCDay()]}</span>
                <span className={["grid h-7 min-w-7 place-items-center rounded-full px-1 font-semibold", isToday ? "bg-ink text-paper" : "text-ink"].join(" ")}>{day.date.getUTCDate()}</span>
                {conflictDayKeys.has(day.key) ? <AlertTriangle className="h-4 w-4 text-berry" aria-label={t("Time conflict", "时间冲突")} /> : null}
                {restConflictDayKeys.has(day.key) ? <Coffee className="h-4 w-4 text-saffron" aria-label={t("Rest time conflict", "休息时间冲突")} /> : null}
                {dateOnly.length ? <span className="w-full truncate text-[11.5px] text-steel" title={dateOnly.map((task) => task.title).join(", ")}>{dateOnly.map((task) => task.title).join(", ")}</span> : null}
              </button>
            );
          })}
        </div>

        <div className="grid grid-cols-[4.5rem_repeat(7,minmax(0,1fr))]">
          <div className="sticky left-0 z-20 border-r border-line bg-paper">
            {hours.map((hour) => (
              <div key={hour} className="border-t border-line px-2 pt-1 text-right text-[11.5px] tracking-[0.04em] text-faint first:border-t-0" style={{ height: HOUR_HEIGHT }}>
                {formatHour(hour)}
              </div>
            ))}
          </div>

          {days.map((day) => {
            const positioned = positionWeekItems(items.filter((item) => item.dateKey === day.key), timeZone);
            return (
              <div
                key={day.key}
                className={[
                  "relative border-r border-line last:border-r-0",
                  selectedDate === day.key ? "bg-ink/[0.03]" : "bg-cloud",
                ].join(" ")}
                style={{ height: timelineHeight }}
                onClick={() => onSelectDate(day.key)}
              >
                {hours.map((hour) => (
                  <div key={hour} className="border-t border-line first:border-t-0" style={{ height: HOUR_HEIGHT }} />
                ))}
                {positioned.map((item) => {
                  const height = Math.min(
                    Math.max(MIN_WEEK_CARD_HEIGHT, ((item.endMinute - item.startMinute) / 60) * HOUR_HEIGHT - 2),
                    timelineHeight - 2,
                  );
                  const top = Math.min((item.startMinute / 60) * HOUR_HEIGHT, timelineHeight - height - 2);
                  const columnWidth = 100 / item.laneCount;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={[
                        "absolute z-10 flex min-w-0 flex-col gap-0.5 overflow-hidden rounded border px-1.5 py-1 text-left shadow-sm transition hover:z-20 hover:shadow-panel",
                        item.style,
                        item.completed ? "opacity-60 line-through" : "",
                      ].join(" ")}
                      style={{
                        top: `${top + 1}px`,
                        height: `${height}px`,
                        left: `calc(${item.lane * columnWidth}% + 2px)`,
                        width: `calc(${columnWidth}% - 4px)`,
                      }}
                      title={`${(item.deadlineTitles ?? [item.title]).join("\n")} · ${weekItemTimeLabel(item, timeZone)}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        onSelectDate(day.key);
                      }}
                    >
                      <span className="block w-full shrink-0 truncate text-[12.5px] font-semibold leading-[17px]">{item.title}</span>
                      <span className={["flex w-full shrink-0 items-center gap-1 text-[11.5px] leading-[17px] opacity-80", item.kind === "deadline" ? "order-first font-semibold" : ""].join(" ")}>{item.kind === "deadline" ? <Flag className="h-3 w-3 shrink-0" aria-hidden /> : <Clock3 className="h-3 w-3 shrink-0" aria-hidden />}<span className="truncate">{weekItemTimeLabel(item, timeZone)}</span></span>
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}



function findRestConflictDayKeys(blocks: TimeBlock[], timeZone: string) {
  return new Set(blocks.filter((block) => block.rest_conflict && block.task_status !== "completed" && block.task_status !== "dismissed").flatMap((block) => touchedDayKeys(block.starts_at, block.ends_at, timeZone)));
}

function buildWeekItems(events: CalendarEvent[], blocks: TimeBlock[], dueTasks: Task[], timeZone: string): WeekItem[] {
  // A deadline is a point in time. Group equal instants so titles do not become
  // unreadably narrow side-by-side columns. The day list retains every task.
  const deadlines = new Map<string, WeekItem>();
  const priorityRank = { normal: 0, high: 1, urgent: 2 };
  const timedTasks = dueTasks.filter((task) => task.due_at).sort((a, b) =>
    Number(a.status === "completed") - Number(b.status === "completed") || priorityRank[b.priority] - priorityRank[a.priority],
  );
  for (const task of timedTasks) {
    const instant = task.due_at!;
    const key = String(new Date(instant).getTime());
    const group = deadlines.get(key);
    if (group) {
      group.deadlineTitles!.push(task.title);
      const count = group.deadlineTitles!.length;
      group.title = t(`${count} tasks due`, `${count} 项任务截止`);
      group.completed = group.completed && task.status === "completed";
    } else {
      deadlines.set(key, {
        id: `due-${task.id}`,
        dateKey: dateKeyForInstant(instant, timeZone),
        title: task.title,
        deadlineTitles: [task.title],
        startsAt: instant,
        endsAt: null,
        style: isPastTask(task, timeZone) ? "bg-mist/60 text-steel border-line" : priorityClass[task.priority],
        kind: "deadline",
        completed: task.status === "completed",
        timeInterpretation: task.time_interpretation,
      });
    }
  }
  return [
    ...events.flatMap((event) => touchedDayKeys(event.starts_at, event.ends_at, timeZone).map((dateKey) => ({
      id: `event-${event.id}-${dateKey}`,
      dateKey,
      title: event.title,
      startsAt: event.starts_at,
      endsAt: event.ends_at,
      style: "border-line bg-mist text-steel",
      kind: "event" as const,
      completed: false,
    }))),
    ...blocks.flatMap((block) => touchedDayKeys(block.starts_at, block.ends_at, timeZone).map((dateKey) => ({
      id: `block-${block.id}-${dateKey}`,
      dateKey,
      title: block.title,
      startsAt: block.starts_at,
      endsAt: block.ends_at,
      style: isPastTask({ starts_at: block.starts_at, ends_at: block.ends_at, due_at: null, due_date: null, status: block.task_status }, timeZone) ? "bg-mist/60 text-steel border-line" : block.rest_conflict ? "border-saffron/40 bg-saffron/15 text-ink" : priorityClass[block.priority],
      timeInterpretation: block.task_time_interpretation,
      kind: "time_block" as const,
      completed: block.task_status === "completed",
    }))),
    ...deadlines.values(),
  ];
}

function positionWeekItems(items: WeekItem[], timeZone: string): PositionedWeekItem[] {
  const normalized = items
    .map((item) => {
      const startMinute = dateKeyForInstant(item.startsAt, timeZone) === item.dateKey ? minuteForInstant(item.startsAt, timeZone) : 0;
      let endMinute = Math.min(1440, startMinute + 30);
      if (item.endsAt) {
        endMinute = dateKeyForInstant(item.endsAt, timeZone) === item.dateKey ? minuteForInstant(item.endsAt, timeZone) : 1440;
        if (endMinute <= startMinute) endMinute = Math.min(1440, startMinute + 30);
      }
      return { ...item, startMinute, endMinute };
    })
    .sort((left, right) => left.startMinute - right.startMinute || left.endMinute - right.endMinute);

  const positioned: PositionedWeekItem[] = [];
  let group: Array<WeekItem & { startMinute: number; endMinute: number }> = [];
  let groupEnd = -1;
  const flushGroup = () => {
    if (!group.length) return;
    const laneEnds: number[] = [];
    const assigned = group.map((item) => {
      let lane = laneEnds.findIndex((endMinute) => endMinute <= item.startMinute);
      if (lane === -1) lane = laneEnds.length;
      laneEnds[lane] = Math.max(item.endMinute, item.startMinute + ((MIN_WEEK_CARD_HEIGHT + 2) / HOUR_HEIGHT) * 60);
      return { ...item, lane };
    });
    const laneCount = Math.max(1, laneEnds.length);
    positioned.push(...assigned.map((item) => ({ ...item, laneCount })));
    group = [];
    groupEnd = -1;
  };

  normalized.forEach((item) => {
    if (group.length && item.startMinute >= groupEnd) flushGroup();
    group.push(item);
    groupEnd = Math.max(groupEnd, item.endMinute, item.startMinute + ((MIN_WEEK_CARD_HEIGHT + 2) / HOUR_HEIGHT) * 60);
  });
  flushGroup();
  return positioned;
}

function weekItemTimeLabel(item: WeekItem, timeZone: string) {
  const schedule = { starts_at: item.kind === "deadline" ? null : item.startsAt, ends_at: item.endsAt, due_at: item.kind === "deadline" ? item.startsAt : null, due_date: null, time_interpretation: item.timeInterpretation };
  const original = sourceTimeZone(schedule, timeZone);
  const primary = scheduleLabel(schedule, timeZone, false, !!original);
  if (!original) return primary;
  return `${primary} (${original}: ${scheduleLabel(schedule, original, true, true)})`;
}

function formatHour(hour: number) {
  if (currentLanguage() === "zh") return `${hour}:00`;
  const suffix = hour < 12 ? "AM" : "PM";
  return `${hour % 12 || 12} ${suffix}`;
}

function groupMonthItems(events: CalendarEvent[], blocks: TimeBlock[], dueTasks: Task[], timeZone: string) {
  const map = new Map<string, MonthItem[]>();
  const add = (item: MonthItem) => {
    const list = map.get(item.dateKey) ?? [];
    list.push(item);
    map.set(item.dateKey, list);
  };

  events.forEach((event) => {
    touchedDayKeys(event.starts_at, event.ends_at, timeZone).forEach((dateKey) => add({
      id: `event-${event.id}-${dateKey}`,
      dateKey,
      title: event.all_day ? event.title : `${compactTime(event.starts_at, timeZone)} ${event.title}`,
      style: "bg-mist/60 text-steel border-line",
      sortKey: event.starts_at,
    }));
  });

  blocks.forEach((block) => {
    touchedDayKeys(block.starts_at, block.ends_at, timeZone).forEach((dateKey) => add({
      id: `block-${block.id}-${dateKey}`,
      dateKey,
      title: `${compactTime(block.starts_at, timeZone)} ${block.title}`,
      style: isPastTask({ starts_at: block.starts_at, ends_at: block.ends_at, due_at: null, due_date: null, status: block.task_status }, timeZone) ? "bg-mist/60 text-steel border-line" : priorityClass[block.priority],
      sortKey: block.starts_at,
    }));
  });

  dueTasks.forEach((task) => {
    if (!task.due_at && !task.due_date) return;
    add({
      id: `due-${task.id}`,
      dateKey: task.due_date ?? dateKeyForInstant(task.due_at!, timeZone),
      title: task.due_at ? t(`Due ${compactTime(task.due_at, timeZone)} ${task.title}`, `截止 ${compactTime(task.due_at, timeZone)} ${task.title}`) : task.title,
      style: isPastTask(task, timeZone) ? "bg-mist/60 text-steel border-line" : priorityClass[task.priority],
      sortKey: task.due_at ?? task.due_date!,
    });
  });

  map.forEach((list) => list.sort((left, right) => left.sortKey.localeCompare(right.sortKey) || left.title.localeCompare(right.title)));
  return map;
}

function buildMonthRange(anchor: Date, timeZone: string) {
  const monthStart = startOfMonth(anchor);
  const gridStart = new Date(monthStart);
  gridStart.setUTCDate(monthStart.getUTCDate() - monthStart.getUTCDay());
  const days = Array.from({ length: 42 }, (_, index) => {
    const date = new Date(gridStart);
    date.setUTCDate(gridStart.getUTCDate() + index);
    return { date, key: toDateKey(date) };
  });
  const end = new Date(gridStart);
  end.setUTCDate(gridStart.getUTCDate() + 42);
  return {
    days,
    startKey: toDateKey(gridStart),
    endKey: toDateKey(end),
    startIso: startOfDayIso(toDateKey(gridStart), timeZone),
    endIso: startOfDayIso(toDateKey(end), timeZone),
  };
}

function buildWeekRange(anchor: Date, timeZone: string) {
  const weekStart = startOfWeek(anchor);
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = new Date(weekStart);
    date.setUTCDate(weekStart.getUTCDate() + index);
    return { date, key: toDateKey(date) };
  });
  const end = new Date(weekStart);
  end.setUTCDate(weekStart.getUTCDate() + 7);
  return {
    days,
    startKey: toDateKey(weekStart),
    endKey: toDateKey(end),
    startIso: startOfDayIso(toDateKey(weekStart), timeZone),
    endIso: startOfDayIso(toDateKey(end), timeZone),
  };
}

function shiftPeriod(anchor: Date, setAnchor: (date: Date) => void, viewMode: ViewMode, amount: number) {
  const next = new Date(anchor);
  if (viewMode === "month") {
    next.setUTCMonth(anchor.getUTCMonth() + amount);
    setAnchor(startOfMonth(next));
    return;
  }
  next.setUTCDate(anchor.getUTCDate() + amount * 7);
  setAnchor(startOfWeek(next));
}

function startOfMonth(date: Date) {
  return new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), 1, 12));
}

function startOfWeek(date: Date) {
  const start = new Date(date);
  start.setUTCDate(date.getUTCDate() - date.getUTCDay());
  return start;
}

function parseDateKey(dateKey: string) {
  return new Date(`${dateKey}T12:00:00Z`);
}

function toDateKey(date: Date) {
  const year = date.getUTCFullYear();
  const month = `${date.getUTCMonth() + 1}`.padStart(2, "0");
  const day = `${date.getUTCDate()}`.padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function formatMonth(date: Date) {
  return new Intl.DateTimeFormat(displayLocale(), { year: "numeric", month: "long", timeZone: "UTC" }).format(date);
}

function formatWeekTitle(days: { date: Date; key: string }[]) {
  const first = days[0]?.date ?? new Date();
  const last = days[days.length - 1]?.date ?? first;
  const startLabel = new Intl.DateTimeFormat(displayLocale(), { month: "short", day: "numeric", timeZone: "UTC" }).format(first);
  const endLabel = new Intl.DateTimeFormat(displayLocale(), { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }).format(last);
  return `${startLabel} - ${endLabel}`;
}
