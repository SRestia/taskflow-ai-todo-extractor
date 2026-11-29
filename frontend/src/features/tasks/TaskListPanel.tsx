import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Circle, Link2, MoreHorizontal, Pencil, Plus, Star, Trash2, X } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";

import { Bi } from "../../components/Bilingual";
import { useTaskDeletion } from "../../app/taskDeletion";
import { EmptyState, ErrorState, LoadingState } from "../../components/StateViews";
import { TimeConflictDetails, TaskSourceLine, TaskTiming } from "../../components/TaskDisplay";
import { isOverdueTask, isPastTask, taskCount } from "../../lib/taskDisplay";
import { refreshWorkQueries } from "../../lib/workQueries";
import { reviewReasonLabel } from "../../lib/reviewReasons";
import { findConflictIds } from "../../lib/calendarConflicts";
import { currentLanguage, dateLocale, t } from "../../lib/i18n";
import { createTask, patchTaskStatus, updateTask } from "../../lib/api";
import { priorityClass } from "../../lib/styles";
import { dateKeyForInstant, localDateTimeToIso, oneHourAfter, toDateTimeInputValue } from "../../lib/timezone";
import type { Priority, Task, TaskEvidence, TaskStatus, TaskUpdatePayload, TimeBlock, TodayTaskPayload } from "../../types/api";

const priorityText: Record<Priority, string> = { urgent: "紧急", high: "高", normal: "普通" };
type ScheduleMode = "date_only" | "deadline" | "time_block";

type DayEntry = {
  evidence: TaskEvidence[];
  timeInterpretation: Record<string, unknown>;
  createdByAI: boolean;
  id: string;
  taskId: number;
  title: string;
  description: string;
  priority: Priority;
  status: TaskStatus;
  isStarred: boolean;
  meetingUrl: string;
  dueAt: string | null;
  dueDate: string | null;
  startsAt: string | null;
  endsAt: string | null;
  reviewReasons: string[];
  restConflict: boolean;
  group: "overdue" | "scheduled" | "unscheduled" | "needs_review" | "completed";
};

export function TaskListPanel({
  date,
  timeZone,
  payload,
  isLoading,
  error,
  onRetry,
  importantTasks,
  presentation = "panel",
  constrainHeight = false,
  emptyState,
}: {
  date: string;
  timeZone: string;
  payload: TodayTaskPayload | undefined;
  isLoading: boolean;
  error: Error | null;
  onRetry: () => void;
  importantTasks?: Task[];
  presentation?: "panel" | "page";
  constrainHeight?: boolean;
  emptyState?: ReactNode;
}) {
  const isImportantList = importantTasks !== undefined;
  const deletion = useTaskDeletion();
  const queryClient = useQueryClient();
  const [openActionId, setOpenActionId] = useState<string | null>(null);
  const [editing, setEditing] = useState<DayEntry | null>(null);
  const [creating, setCreating] = useState(false);
  const statusMutation = useMutation({
    mutationFn: ({ taskId, status }: { taskId: number; status: TaskStatus }) => patchTaskStatus(taskId, status),
    onSettled: () => refreshWorkQueries(queryClient),
  });
  const editMutation = useMutation({
    mutationFn: ({ taskId, payload }: { taskId: number; payload: TaskUpdatePayload }) => updateTask(taskId, payload),
    onSuccess: () => {
      setEditing(null);
      setOpenActionId(null);
    },
    onSettled: () => refreshWorkQueries(queryClient),
  });
  const createMutation = useMutation({
    mutationFn: createTask,
    onSuccess: () => {
      setCreating(false);
    },
    onSettled: () => refreshWorkQueries(queryClient),
  });
  const starMutation = useMutation({
    mutationFn: ({ taskId, isStarred }: { taskId: number; isStarred: boolean }) => updateTask(taskId, { is_starred: isStarred }),
    onSuccess: () => setOpenActionId(null),
    onSettled: () => refreshWorkQueries(queryClient),
  });
  const entries = isImportantList
    ? importantTasks.filter((task) => task.status !== "dismissed" && task.is_starred)
      .sort((a, b) => Number(a.status === "completed") - Number(b.status === "completed"))
      .map((task) => fromTask(task, task.status === "completed" ? "completed" : task.starts_at ? "scheduled" : "unscheduled"))
    : payload ? buildDayEntries(payload) : [];
  const busy = statusMutation.isPending || editMutation.isPending || createMutation.isPending || starMutation.isPending || deletion.isPending;
  const conflictIds = findConflictIds(entries);
  const Container = presentation === "page" ? "section" : "aside";

  return (
    <Container className={presentation === "page" ? "flex min-w-0 flex-1 flex-col" : constrainHeight ? "surface relative flex h-fit min-h-0 min-w-0 flex-col rounded-xl p-5 xl:h-full xl:overflow-hidden" : "surface sticky top-5 relative h-fit rounded-xl p-5"} aria-label={isImportantList ? t("Important tasks", "重要事项") : undefined}>
      {presentation === "panel" ? <div className="mb-5 flex shrink-0 items-start justify-between gap-4">
        <div>
          <p className="kicker">{isImportantList ? <Bi en="Starred" zh="已标星" /> : <Bi en="Day list" zh="日程" />} · <span>{taskCount(entries.length)}</span></p>
          <h2 className="display mt-2 text-[24px] leading-[1.1]">{isImportantList ? t("Your important tasks", "你标记的重要事项") : formatFullDate(date)}</h2>
        </div>
        {!isImportantList ? <button
          className="primary-button shrink-0 px-3"
          type="button"
          onClick={() => { createMutation.reset(); setCreating(true); }}
          disabled={busy}
          aria-label={t("Create task", "新建任务")}
        >
          <Plus className="h-4 w-4" aria-hidden />
          <span className="hidden sm:inline">{t("New task", "新建任务")}</span>
        </button> : null}
      </div> : null}

      {isLoading ? <LoadingState label={isImportantList ? t("Loading important tasks", "正在加载重要事项") : t("Loading day list", "正在加载日程")} /> : null}
      {error ? <ErrorState message={error.message} onRetry={onRetry} /> : null}
      {statusMutation.isError ? <ErrorState message={t(`Could not update task #${statusMutation.variables.taskId}. ${statusMutation.error.message}`, `无法更新任务 #${statusMutation.variables.taskId}。${statusMutation.error.message}`)} /> : null}
      {starMutation.isError ? <ErrorState message={t(`Could not update the star. ${starMutation.error.message}`, `无法更新星标。${starMutation.error.message}`)} /> : null}
      {deletion.isError ? <ErrorState message={t("Could not delete the task. Please try again.", "删除失败，请重试。")} /> : null}
      {!isLoading && !error && entries.length === 0 ? emptyState ?? <EmptyState title={isImportantList ? t("No important tasks yet", "还没有重要事项") : t("No tasks on this day", "这一天没有任务")} description={isImportantList ? t("In the calendar Day list, open a task’s actions and mark it as important.", "在日历的 Day List 中展开任务操作，点击星标即可添加。") : undefined} /> : null}

      <div className={presentation === "page" ? "grid items-start gap-4 xl:grid-cols-2 2xl:grid-cols-3" : constrainHeight ? "min-h-0 space-y-3 xl:flex-1 xl:overflow-y-auto xl:overscroll-contain xl:pr-2 xl:[scrollbar-gutter:stable] xl:[scrollbar-width:thin] xl:[scrollbar-color:rgb(var(--faint))_rgb(var(--mist))]" : "space-y-3"}>
        {entries.map((entry) => (
          <DayTaskRow
            timeZone={timeZone}
            key={entry.id}
            entry={entry}
            hasConflict={conflictIds.has(entry.id)}
            hasRestConflict={entry.restConflict}
            busy={busy}
            actionsOpen={openActionId === entry.id}
            onOpenActions={() => setOpenActionId(openActionId === entry.id ? null : entry.id)}
            onCloseActions={() => setOpenActionId(null)}
            onEdit={() => { editMutation.reset(); setEditing(entry); }}
            onDelete={() => deletion.mutate(entry.taskId)}
            onStar={() => starMutation.mutate({ taskId: entry.taskId, isStarred: !entry.isStarred })}
            onToggle={() => statusMutation.mutate({ taskId: entry.taskId, status: entry.status === "completed" ? "todo" : "completed" })}
          />
        ))}
      </div>
      {editing ? (
        <TaskEditDialog
          title={t("Edit task", "编辑任务")}
          entry={editing}
          timeZone={timeZone}
          busy={editMutation.isPending}
          error={editMutation.error?.message}
          onClose={() => setEditing(null)}
          onSave={(payload) => editMutation.mutate({ taskId: editing.taskId, payload })}
        />
      ) : null}
      {creating ? (
        <TaskEditDialog
          title={t("Create task", "新建任务")}
          entry={newEntryForDate(date, timeZone)}
          timeZone={timeZone}
          busy={createMutation.isPending}
          error={createMutation.error?.message}
          onClose={() => setCreating(false)}
          onSave={(payload) => createMutation.mutate(payload)}
        />
      ) : null}
    </Container>
  );
}

function DayTaskRow({
  timeZone,
  entry,
  hasConflict,
  hasRestConflict,
  busy,
  actionsOpen,
  onOpenActions,
  onCloseActions,
  onEdit,
  onDelete,
  onStar,
  onToggle,
}: {
  timeZone: string;
  entry: DayEntry;
  hasConflict: boolean;
  hasRestConflict: boolean;
  busy: boolean;
  actionsOpen: boolean;
  onOpenActions: () => void;
  onCloseActions: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onStar: () => void;
  onToggle: () => void;
}) {
  const done = entry.status === "completed";
  const schedule = { starts_at: entry.startsAt, ends_at: entry.endsAt, due_at: entry.dueAt, due_date: entry.dueDate, time_interpretation: entry.timeInterpretation };
  const urgent = entry.group === "overdue" || isOverdueTask({ ...schedule, status: entry.status }, timeZone);
  const past = isPastTask({ ...schedule, status: entry.status }, timeZone);
  const pointerStart = useRef<number | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  if (!actionsOpen && confirmingDelete) setConfirmingDelete(false);

  return (
    <div
      className="relative overflow-hidden rounded-lg"
      onPointerDown={(event) => {
        pointerStart.current = event.clientX;
      }}
      onPointerUp={(event) => {
        if (pointerStart.current === null) return;
        const distance = event.clientX - pointerStart.current;
        pointerStart.current = null;
        if (Math.abs(distance) > 48) {
          onOpenActions();
        } else if (actionsOpen) {
          onCloseActions();
        }
      }}
    >
      <article
        className={[
          "relative z-10 flex gap-3 rounded-lg border bg-cloud p-3 transition-transform duration-200",
          past ? "border-line bg-mist/60 text-steel" : hasConflict ? "border-berry/30 bg-berry/10" : hasRestConflict ? "border-saffron/40 bg-saffron/10" : "border-line",
          actionsOpen ? "-translate-x-36" : "translate-x-0",
        ].join(" ")}
      >
        <button
          type="button"
          className={[
            "mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border transition",
            done ? "border-sea bg-sea text-paper" : "border-line text-faint hover:border-sea hover:text-sea",
          ].join(" ")}
          disabled={busy}
          onClick={onToggle}
          aria-label={done ? t("Mark task as unfinished", "标记为未完成") : t("Mark task as completed", "标记为已完成")}
        >
          {done ? <Check className="h-4 w-4" aria-hidden /> : <Circle className="h-4 w-4" aria-hidden />}
        </button>
        <div className="min-w-0 flex-1">
          <div className="flex items-start gap-1.5">
            {entry.isStarred ? <Star className="mt-0.5 h-4 w-4 shrink-0 fill-saffron text-saffron" role="img" aria-label={t("Marked as important", "已标为重要")} /> : null}
            <p className={["line-clamp-2 text-[15.5px] font-semibold tracking-[-0.01em] [overflow-wrap:anywhere]", done ? "text-steel line-through" : past ? "text-steel" : "text-ink"].join(" ")} title={entry.title}>{entry.title}</p>
          </div>
          <div className={["mt-1", urgent ? "font-semibold text-berry" : "text-steel"].join(" ")}><TaskTiming task={schedule} timeZone={timeZone} /></div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-sm">
            {urgent ? <span className="text-xs font-semibold text-berry">{t("Overdue", "已逾期")}</span> : null}
            {hasConflict ? <span className="pill border-berry/30 bg-berry/10 text-berry">{t("Time conflict", "时间冲突")}</span> : null}
            {hasRestConflict ? <span className="pill border-saffron/40 bg-saffron/15 text-saffron">{t("Rest time conflict", "休息时间冲突")}</span> : null}
            {entry.status === "needs_review" ? <span className="pill border-saffron/40 bg-saffron/15 font-semibold text-ink">{t("Needs review", "待确认")}</span> : null}
            {entry.priority !== "normal" && !done ? (
              <span className={["pill", priorityClass[entry.priority]].join(" ")}>{t(entry.priority, priorityText[entry.priority])}</span>
            ) : null}
          </div>
          <TaskSourceLine evidence={entry.evidence} createdByAI={entry.createdByAI} />
          <TimeConflictDetails interpretation={entry.timeInterpretation} />
          {entry.meetingUrl ? (
            <a className="mt-2 flex min-w-0 items-center gap-1.5 truncate text-sm font-medium text-sea hover:underline" href={entry.meetingUrl} target="_blank" rel="noreferrer">
              <Link2 className="h-4 w-4 shrink-0" aria-hidden />
              <span className="truncate">{entry.meetingUrl}</span>
            </a>
          ) : null}
          {entry.status === "needs_review" ? entry.reviewReasons.filter((reason) => reason !== "rest_time_conflict" && reason !== "possible_duplicate" && reason !== "conflicting_time_statements").map((reason) => <p key={reason} className="mt-2 break-words text-xs text-saffron">{reviewReasonLabel(reason)}</p>) : null}
        </div>
        <button
          className="grid h-7 w-7 shrink-0 place-items-center rounded-lg text-steel transition hover:bg-mist hover:text-ink"
          type="button"
          onPointerDown={(event) => event.stopPropagation()}
          onClick={onOpenActions}
          aria-label={t("More actions", "更多操作")}
          aria-expanded={actionsOpen}
        >
          <MoreHorizontal className="h-4 w-4" aria-hidden />
        </button>
      </article>
      <div className={["absolute inset-y-0 right-0 z-0 flex w-36 transition-opacity duration-200", actionsOpen ? "opacity-100" : "pointer-events-none opacity-0"].join(" ")} onPointerDown={(event) => event.stopPropagation()} onPointerUp={(event) => event.stopPropagation()}>
        <button className="grid flex-1 place-items-center bg-saffron text-ink" type="button" disabled={busy} onClick={onStar} aria-label={entry.isStarred ? t("Remove from important", "取消重要标记") : t("Mark as important", "标为重要")} title={entry.isStarred ? t("Remove from important", "取消重要标记") : t("Mark as important", "标为重要")} aria-pressed={entry.isStarred} tabIndex={actionsOpen ? undefined : -1}>
          <Star className={["h-4 w-4", entry.isStarred ? "fill-current" : ""].join(" ")} aria-hidden />
        </button>
        <button className="grid flex-1 place-items-center bg-ink text-paper" type="button" disabled={busy} onClick={onEdit} aria-label={t("Edit task", "编辑任务")} tabIndex={actionsOpen ? undefined : -1}>
          <Pencil className="h-4 w-4" aria-hidden />
        </button>
        <button className="grid flex-1 place-items-center bg-berry text-paper" type="button" disabled={busy}
          onClick={() => { if (confirmingDelete) onDelete(); else setConfirmingDelete(true); }}
          aria-label={confirmingDelete ? t("Confirm delete", "确认删除") : t("Delete task", "删除任务")}
          title={confirmingDelete ? t("Tap again to delete", "再次点击以删除") : t("Delete task", "删除任务")} tabIndex={actionsOpen ? undefined : -1}>
          {confirmingDelete ? <span className="text-[12px] font-semibold">{t("Delete?", "删除？")}</span> : <Trash2 className="h-4 w-4" aria-hidden />}
        </button>
      </div>
    </div>
  );
}

function TaskEditDialog({ title: dialogTitle, entry, timeZone, busy, error, onClose, onSave }: { title: string; entry: DayEntry; timeZone: string; busy: boolean; error?: string; onClose: () => void; onSave: (payload: TaskUpdatePayload) => void }) {
  const [title, setTitle] = useState(entry.title);
  const [isStarred, setIsStarred] = useState(entry.isStarred);
  const [dueAt, setDueAt] = useState(toDateTimeInputValue(entry.dueAt ?? entry.endsAt, timeZone));
  const [dueDate, setDueDate] = useState(entry.dueDate ?? (entry.dueAt ? dateKeyForInstant(entry.dueAt, timeZone) : ""));
  const [scheduleMode, setScheduleMode] = useState<ScheduleMode>(entry.startsAt && entry.endsAt ? "time_block" : entry.dueDate ? "date_only" : "deadline");
  const [startsAt, setStartsAt] = useState(toDateTimeInputValue(entry.startsAt ?? entry.dueAt, timeZone));
  const [endsAt, setEndsAt] = useState(toDateTimeInputValue(entry.endsAt, timeZone) || oneHourAfter(entry.startsAt ?? entry.dueAt, timeZone));
  const [description, setDescription] = useState(entry.description);
  let invalidTime = "";
  let deadlineIso: string | null = null;
  let startIso: string | null = null;
  let endIso: string | null = null;
  try {
    if (scheduleMode === "deadline") {
      if (!dueAt) invalidTime = t("Choose a due time.", "请选择截止时间。");
      else deadlineIso = localDateTimeToIso(dueAt, timeZone);
    } else if (scheduleMode === "time_block") {
      if (!startsAt || !endsAt) invalidTime = t("Choose a start and end time.", "请选择开始和结束时间。");
      else {
        startIso = localDateTimeToIso(startsAt, timeZone);
        endIso = localDateTimeToIso(endsAt, timeZone);
        if (new Date(endIso) <= new Date(startIso)) invalidTime = t("End time must be after start time.", "结束时间必须晚于开始时间。");
      }
    } else if (!dueDate) invalidTime = t("Choose a date.", "请选择日期。");
  } catch {
    invalidTime = t("This local time is missing or repeated because of daylight saving. Choose another time.", "由于夏令时，这个本地时间不存在或重复，请选择其他时间。");
  }

  return (
    <div className="modal-backdrop">
      <form
        role="dialog"
        aria-modal="true"
        aria-label={dialogTitle}
        className="modal-panel"
        onSubmit={(event) => {
          event.preventDefault();
          if (busy || invalidTime) return;
          onSave({
            title: title.trim(),
            is_starred: isStarred,
            due_at: scheduleMode === "deadline" ? deadlineIso : null,
            due_date: scheduleMode === "date_only" ? dueDate : null,
            starts_at: scheduleMode === "time_block" ? startIso : null,
            ends_at: scheduleMode === "time_block" ? endIso : null,
            description,
          });
        }}
      >
        <div className="mb-5 flex items-center justify-between gap-3">
          <div>
            <p className="kicker">{entry.taskId ? <Bi en="Task" zh="任务" /> : <Bi en="New task" zh="新任务" />}</p>
            <h3 className="display mt-2 text-[26px] leading-[1.08]">{dialogTitle}</h3>
          </div>
          <button className="icon-button" type="button" disabled={busy} onClick={onClose} aria-label={t("Close editor", "关闭编辑器")}>
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>
        <fieldset className="space-y-4" disabled={busy}>
          <button className={["secondary-button", isStarred ? "border-saffron/50 text-saffron" : ""].join(" ")} type="button" aria-pressed={isStarred} onClick={() => setIsStarred(!isStarred)}>
            <Star className={["h-4 w-4", isStarred ? "fill-current" : ""].join(" ")} aria-hidden />
            {t("Important", "重要事项")}
          </button>
          <label className="block">
            <span className="field-label">{t("Title", "标题")}</span>
            <input className="field" value={title} onChange={(event) => setTitle(event.target.value)} />
          </label>
          <div>
            <span className="field-label">{t("Schedule type", "日程类型")}</span>
            <div className="segmented grid-cols-3">
              <button className={["segment px-2", scheduleMode === "date_only" ? "segment-active" : ""].join(" ")} type="button" onClick={() => setScheduleMode("date_only")}>{t("Date only", "仅日期")}</button>
              <button
                className={["segment", scheduleMode === "deadline" ? "segment-active" : ""].join(" ")}
                type="button"
                onClick={() => setScheduleMode("deadline")}
              >
                {t("Deadline", "截止日期")}
              </button>
              <button
                className={["segment", scheduleMode === "time_block" ? "segment-active" : ""].join(" ")}
                type="button"
                onClick={() => setScheduleMode("time_block")}
              >
                {t("Time block", "时间段")}
              </button>
            </div>
          </div>
          {scheduleMode === "date_only" ? (
            <label className="block">
              <span className="field-label">{t("Due date", "截止日期")}</span>
              <input className="field" type="date" value={dueDate} onChange={(event) => setDueDate(event.target.value)} />
            </label>
          ) : scheduleMode === "deadline" ? (
            <label className="block">
              <span className="field-label">{t("Due time", "截止时间")}</span>
              <input className="field" type="datetime-local" value={dueAt} onChange={(event) => setDueAt(event.target.value)} />
            </label>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block">
                <span className="field-label">{t("Start", "开始")}</span>
                <input className="field" type="datetime-local" value={startsAt} onChange={(event) => setStartsAt(event.target.value)} />
              </label>
              <label className="block">
                <span className="field-label">{t("End", "结束")}</span>
                <input className="field" type="datetime-local" value={endsAt} onChange={(event) => setEndsAt(event.target.value)} />
              </label>
            </div>
          )}
          {invalidTime ? <p className="text-sm font-medium text-berry">{invalidTime}</p> : null}
          <p className="text-sm text-steel">{t("Priority updates automatically from the deadline and AI importance assessment.", "优先级会根据截止时间和 AI 重要性评估自动更新。")}</p>
          <label className="block">
            <span className="field-label">{t("Description", "描述")}</span>
            <textarea className="min-h-24 field" value={description} onChange={(event) => setDescription(event.target.value)} />
          </label>
        </fieldset>
        {error ? <ErrorState message={error} /> : null}
        <div className="mt-5 flex justify-end gap-2">
          <button className="secondary-button" type="button" disabled={busy} onClick={onClose}>
            {t("Cancel", "取消")}
          </button>
          <button className="primary-button" type="submit" disabled={busy || !title.trim() || Boolean(invalidTime)}>
            {dialogTitle === t("Create task", "新建任务") ? t("Create", "创建") : t("Save", "保存")}
          </button>
        </div>
      </form>
    </div>
  );
}

function buildDayEntries(payload: TodayTaskPayload): DayEntry[] {
  return [
    ...payload.overdue.map((task) => fromTask(task, "overdue")),
    ...payload.scheduled.map(fromBlock),
    ...payload.unscheduled.map((task) => fromTask(task, "unscheduled")),
    ...payload.needs_review.map((task) => fromTask(task, "needs_review")),
    ...payload.completed.map((task) => fromTask(task, "completed")),
  ];
}

function fromBlock(block: TimeBlock): DayEntry {
  return {
    evidence: block.task_evidence ?? [],
    timeInterpretation: block.task_time_interpretation ?? {},
    createdByAI: block.task_created_by_ai ?? true,
    isStarred: block.task_is_starred ?? false,
    id: `scheduled-${block.id}`,
    taskId: block.task,
    title: block.title,
    description: block.task_description,
    priority: block.priority,
    status: block.task_status,
    meetingUrl: block.meeting_url,
    dueAt: block.ends_at,
    dueDate: null,
    startsAt: block.starts_at,
    endsAt: block.ends_at,
    reviewReasons: block.task_review_reasons ?? (block.rest_conflict ? ["rest_time_conflict"] : []),
    restConflict: block.rest_conflict,
    group: "scheduled",
  };
}

function fromTask(task: Task, group: DayEntry["group"]): DayEntry {
  return {
    evidence: task.evidence,
    timeInterpretation: task.time_interpretation,
    createdByAI: task.created_by_ai,
    isStarred: task.is_starred,
    id: `${group}-${task.id}`,
    taskId: task.id,
    title: task.title,
    description: task.description,
    priority: task.priority,
    status: task.status,
    meetingUrl: task.meeting_url,
    dueAt: task.due_at,
    dueDate: task.due_date,
    startsAt: task.starts_at,
    endsAt: task.ends_at,
    reviewReasons: task.review_reasons,
    restConflict: task.review_reasons.includes("rest_time_conflict"),
    group,
  };
}

function newEntryForDate(dateKey: string, timeZone: string): DayEntry {
  return {
    evidence: [],
    timeInterpretation: {},
    createdByAI: false,
    isStarred: false,
    id: "new-task",
    taskId: 0,
    title: "",
    description: "",
    priority: "normal",
    status: "todo",
    meetingUrl: "",
    dueAt: localDateTimeToIso(`${dateKey}T09:00`, timeZone),
    dueDate: null,
    startsAt: null,
    endsAt: null,
    reviewReasons: [],
    restConflict: false,
    group: "unscheduled",
  };
}


function formatFullDate(dateKey: string) {
  const [year, month, day] = dateKey.split("-").map(Number);
  return new Intl.DateTimeFormat(currentLanguage() === "zh" ? dateLocale() : "en-US", { month: "long", day: "numeric", weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(year, month - 1, day)));
}
