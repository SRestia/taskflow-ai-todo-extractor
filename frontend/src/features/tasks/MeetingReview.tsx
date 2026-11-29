import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Bi } from "../../components/Bilingual";
import { useTaskDeletion } from "../../app/taskDeletion";
import { TimeConflictDetails, TaskSourceLine } from "../../components/TaskDisplay";
import { acknowledgeTaskReview, updateTask } from "../../lib/api";
import { t } from "../../lib/i18n";
import { reviewReasonLabel } from "../../lib/reviewReasons";
import { rangeLabel } from "../../lib/taskDisplay";
import { localDateTimeToIso, oneHourAfter, toDateTimeInputValue } from "../../lib/timezone";
import { refreshWorkQueries } from "../../lib/workQueries";
import type { Task, TaskUpdatePayload } from "../../types/api";
import { ACKNOWLEDGEABLE_REASONS, keepOverlap, proposedSlot } from "./reviewQueue";
import type { MeetingReviewItem } from "./reviewQueue";

export function MeetingReviewDialog({ items, timeZone, onClose }: { items: MeetingReviewItem[]; timeZone: string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="modal-panel max-w-2xl" role="dialog" aria-modal="true" aria-label={t("Review meeting times", "确认会议时间")}>
        <div className="mb-2 flex items-start justify-between gap-3">
          <div>
            <p className="kicker"><Bi en="Meetings to review" zh="会议待确认" /></p>
            <h2 className="display mt-2 text-[26px] leading-8">{t("Review meeting times", "确认会议时间")}</h2>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label={t("Close review", "关闭")}><X className="h-4 w-4" aria-hidden /></button>
        </div>
        <p className="text-sm text-steel">
          {t("These meetings overlap each other, fall in your rest time, or don't have a confirmed time slot yet. Set the time and save, or delete the ones you don't need.",
            "这些会议之间时间重叠、落在休息时间内，或者还没有确定的时段。设置时间后保存，或删除不需要的会议。")}
        </p>
        <div className="rule mt-4" aria-hidden />
        {items.length === 0 ? (
          <div className="py-10 text-center">
            <Check className="mx-auto h-6 w-6 text-sea" aria-hidden />
            <p className="mt-2 font-semibold">{t("All meeting times are reviewed.", "所有会议时间都已确认。")}</p>
            <button className="secondary-button mt-4" type="button" onClick={onClose}>{t("Done", "完成")}</button>
          </div>
        ) : (
          <ul className="divide-y divide-line">
            {items.map((item) => <ReviewRow key={item.task.id} item={item} timeZone={timeZone} />)}
          </ul>
        )}
      </div>
    </div>
  );
}

function ReviewRow({ item: { task, overlaps }, timeZone }: { item: MeetingReviewItem; timeZone: string }) {
  const deletion = useTaskDeletion();
  const queryClient = useQueryClient();
  const slot = proposedSlot(task);
  const dateOnlyStart = !slot.starts && task.due_date ? `${task.due_date}T09:00` : "";
  const [startsAt, setStartsAt] = useState(slot.starts ? toDateTimeInputValue(slot.starts, timeZone) : dateOnlyStart);
  const [endsAt, setEndsAt] = useState(slot.ends ? toDateTimeInputValue(slot.ends, timeZone)
    : slot.starts ? oneHourAfter(slot.starts, timeZone) : dateOnlyStart ? `${task.due_date}T10:00` : "");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const mutation = useMutation({
    mutationFn: (payload: TaskUpdatePayload) => updateTask(task.id, payload),
    // A time the user saved is deliberate, even if it still overlaps another meeting.
    onSuccess: (saved) => { if (saved.status !== "dismissed") keepOverlap(saved); },
    onSettled: () => refreshWorkQueries(queryClient),
  });
  const busy = mutation.isPending || deletion.isPending;
  let invalid = "";
  let startIso = "";
  let endIso = "";
  try {
    if (!startsAt || !endsAt) invalid = t("Choose a start and end time.", "请选择开始和结束时间。");
    else {
      startIso = localDateTimeToIso(startsAt, timeZone);
      endIso = localDateTimeToIso(endsAt, timeZone);
      if (Date.parse(endIso) <= Date.parse(startIso)) invalid = t("End time must be after start time.", "结束时间必须晚于开始时间。");
    }
  } catch {
    invalid = t("This local time is missing or repeated because of daylight saving. Choose another time.", "由于夏令时，这个本地时间不存在或重复，请选择其他时间。");
  }
  const reasons = [
    ...overlaps.map((other) => t(`Overlaps “${other.title}” (${rangeLabel(other.starts_at!, other.ends_at!, timeZone, true)}).`, `与「${other.title}」时间重叠（${rangeLabel(other.starts_at!, other.ends_at!, timeZone, true)}）。`)),
    ...task.review_reasons.filter((reason) => reason !== "possible_duplicate" && reason !== "conflicting_time_statements").map(reviewReasonLabel),
  ];
  return (
    <li className="py-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-[16px] font-semibold leading-6 [overflow-wrap:anywhere]">{task.title}</h3>
          <p className="mt-0.5 text-sm text-steel">{task.starts_at && task.ends_at ? rangeLabel(task.starts_at, task.ends_at, timeZone, true) : t("No time slot yet", "尚未确定时段")}</p>
        </div>
        {confirmingDelete ? (
          <div className="flex shrink-0 items-center gap-1.5" role="group" aria-label={t("Confirm delete", "确认删除")}>
            <button type="button" className="rounded-md px-2.5 py-1.5 text-[13px] text-steel transition hover:bg-mist" onClick={() => setConfirmingDelete(false)}>{t("Cancel", "取消")}</button>
            <button type="button" className="rounded-md bg-berry px-2.5 py-1.5 text-[13px] font-medium text-paper transition hover:bg-berry/90 disabled:opacity-50"
              disabled={busy} onClick={() => deletion.mutate(task.id)}>{t("Delete", "删除")}</button>
          </div>
        ) : (
          <button className="grid h-9 w-9 shrink-0 place-items-center rounded-md text-faint transition hover:bg-berry/10 hover:text-berry disabled:opacity-50" type="button"
            disabled={busy} onClick={() => setConfirmingDelete(true)} aria-label={t(`Delete ${task.title}`, `删除「${task.title}」`)} title={t("Delete task", "删除任务")}>
            <Trash2 className="h-4 w-4" aria-hidden />
          </button>
        )}
      </div>
      {reasons.length ? (
        <ul className="mt-3 space-y-1 rounded-lg border border-saffron/30 bg-saffron/10 px-3 py-2 text-[13.5px] text-ink">
          {reasons.map((reason) => <li key={reason} className="flex gap-2"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-saffron" aria-hidden />{reason}</li>)}
        </ul>
      ) : null}
      {deletion.isError ? <p role="alert" className="mt-2 text-sm text-berry">{t("Could not delete the task. Please try again.", "删除失败，请重试。")}</p> : null}
      <TaskSourceLine evidence={task.evidence} createdByAI={task.created_by_ai} />
      <TimeConflictDetails interpretation={task.time_interpretation} />
      <form className="mt-3 grid items-end gap-3 sm:grid-cols-[1fr_1fr_auto]" onSubmit={(event) => {
        event.preventDefault();
        if (!invalid && !busy) mutation.mutate({ starts_at: startIso, ends_at: endIso, due_at: null, due_date: null });
      }}>
        <label className="block">
          <span className="field-label">{t("Start", "开始")}</span>
          <input className="field" type="datetime-local" value={startsAt} onChange={(event) => setStartsAt(event.target.value)} />
        </label>
        <label className="block">
          <span className="field-label">{t("End", "结束")}</span>
          <input className="field" type="datetime-local" value={endsAt} onChange={(event) => setEndsAt(event.target.value)} />
        </label>
        <button className="primary-button" type="submit" disabled={!!invalid || busy}>{t("Save time", "保存时间")}</button>
      </form>
      {task.review_reasons.some((reason) => ACKNOWLEDGEABLE_REASONS.has(reason)) ? (
        <KeepAnywayButton task={task} className="mt-2" onKept={() => { if (overlaps.length) keepOverlap(task); }} />
      ) : overlaps.length && task.status !== "needs_review" ? (
        <button className="mt-2 text-[13px] font-semibold text-steel underline decoration-line underline-offset-4 hover:text-ink" type="button" onClick={() => keepOverlap(task)}>
          {t("Keep this time; the overlap is fine", "保留此时间，重叠没关系")}
        </button>
      ) : null}
      {invalid ? <p className="mt-2 text-sm font-medium text-berry">{invalid}</p> : null}
      {mutation.isError ? <p className="mt-2 text-sm text-berry" role="alert">{mutation.error.message}</p> : null}
    </li>
  );
}

/** "I know, keep it": accepts rest-time and invite reminders that confirming a time cannot clear. */
export function KeepAnywayButton({ task, className = "", onKept }: { task: Task; className?: string; onKept?: () => void }) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => acknowledgeTaskReview(task.id),
    onSuccess: () => onKept?.(),
    onSettled: () => refreshWorkQueries(queryClient),
  });
  return (
    <div className={className}>
      <button className="secondary-button min-h-9 px-3 text-[13px]" type="button" disabled={mutation.isPending} onClick={() => mutation.mutate()}
        title={t("Accept this reminder and keep the task as it is. Changing its time later checks again.", "接受这条提醒并保留任务；以后改时间会重新检查。")}>
        <Check className="h-3.5 w-3.5" aria-hidden />
        {t("I know, keep it anyway", "我知道了，照样保留")}
      </button>
      {mutation.isError ? <p className="mt-2 text-sm text-berry" role="alert">{mutation.error.message}</p> : null}
    </div>
  );
}
