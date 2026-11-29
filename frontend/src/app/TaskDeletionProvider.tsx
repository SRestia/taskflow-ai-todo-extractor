import { useQueryClient } from "@tanstack/react-query";
import { RotateCcw, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { deleteTask, undoDeleteTask } from "../lib/api";
import { t, useLanguage } from "../lib/i18n";
import { refreshWorkQueries } from "../lib/workQueries";
import type { TaskDeletion } from "../types/api";
import { TaskDeletionContext } from "./taskDeletion";

export function TaskDeletionProvider({ children }: { children: ReactNode }) {
  const [entries, setEntries] = useState<TaskDeletion[]>([]);
  const alive = useRef(true);
  useLanguage();
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);
  const dismiss = useCallback((token: string) => {
    setEntries((current) => current.filter((entry) => entry.undo_token !== token));
  }, []);
  const remove = useCallback(async (id: number) => {
    const result = await deleteTask(id);
    if (alive.current) setEntries((current) => [...current, result]);
    return result.task;
  }, []);
  return (
    <TaskDeletionContext.Provider value={remove}>
      {children}
      {entries.length ? (
        <section className="fixed inset-x-4 z-[70] flex max-h-[calc(100dvh-2rem)] flex-col gap-2 overflow-y-auto sm:left-auto sm:right-6 sm:w-[420px]" style={{ bottom: "max(1rem, env(safe-area-inset-bottom))" }} aria-label={t("Deleted tasks", "已删除的任务")}>
          {entries.map((entry) => <UndoNotification key={entry.undo_token} entry={entry} onDismiss={dismiss} />)}
        </section>
      ) : null}
    </TaskDeletionContext.Provider>
  );
}

function UndoNotification({ entry, onDismiss }: { entry: TaskDeletion; onDismiss: (token: string) => void }) {
  const client = useQueryClient();
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const inFlight = useRef(false);
  const remaining = useRef(8000);
  const alive = useRef(true);
  const paused = hovered || focused || busy || error;
  const token = entry.undo_token;
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);
  useEffect(() => {
    if (paused) return;
    const started = Date.now();
    const timer = window.setTimeout(() => onDismiss(token), remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - started));
    };
  }, [paused, token, onDismiss]);
  async function undo() {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(false);
    try {
      await undoDeleteTask(entry.task.id, token);
      if (alive.current) {
        onDismiss(token);
        void refreshWorkQueries(client);
      }
    } catch {
      if (alive.current) setError(true);
    } finally {
      inFlight.current = false;
      if (alive.current) setBusy(false);
    }
  }
  return (
    <div className="rounded-xl border border-line bg-cloud px-4 py-3 text-ink shadow-panel" role="status" aria-live="polite" aria-atomic="true"
      onMouseEnter={() => setHovered(true)} onMouseLeave={() => setHovered(false)}
      onFocusCapture={() => setFocused(true)} onBlurCapture={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false); }}>
      <div className="flex items-center gap-3">
        <p className="min-w-0 flex-1 break-words text-sm" title={entry.task.title}>
          {t(`Deleted task “${entry.task.title}”`, `已删除任务「${entry.task.title}」`)}
        </p>
        <button className="flex min-h-10 shrink-0 items-center gap-1.5 rounded-md px-2 text-sm font-semibold text-sea hover:bg-sea/10 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea disabled:opacity-60" type="button" disabled={busy} onClick={() => void undo()}>
          <RotateCcw className="h-4 w-4" aria-hidden />
          {busy ? t("Restoring…", "正在恢复…") : error ? t("Retry undo", "重试撤销") : t("Undo", "撤销")}
        </button>
        <button className="icon-button shrink-0" type="button" disabled={busy} onClick={() => onDismiss(token)} aria-label={t("Dismiss notification", "关闭提示")}><X className="h-4 w-4" aria-hidden /></button>
      </div>
      {error ? <p className="mt-1 text-sm text-berry" role="alert">{t("Could not restore the task. Try again, or refresh if it changed elsewhere.", "恢复失败，请重试；若任务已在其他页面修改，请刷新确认。")} </p> : null}
    </div>
  );
}
