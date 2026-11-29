import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, Check, X } from "lucide-react";
import { useState } from "react";
import { createPortal } from "react-dom";

import { Bi } from "../../components/Bilingual";
import { fetchImportantReminders, updateTask } from "../../lib/api";
import { t } from "../../lib/i18n";
import { senderDisplay } from "../../lib/taskDisplay";
import { refreshWorkQueries } from "../../lib/workQueries";
import type { Task } from "../../types/api";

export function ImportantReminderStrip({ onOpen }: { onOpen: (id: number) => void }) {
  const queryClient = useQueryClient();
  const [showAll, setShowAll] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const query = useQuery({ queryKey: ["important-reminders"], queryFn: fetchImportantReminders, refetchInterval: 60000 });
  const seenMutation = useMutation({
    mutationFn: (id: number) => updateTask(id, { important_reminder_seen: true }),
    onSettled: () => refreshWorkQueries(queryClient),
  });
  const items = query.data ?? [];
  if (!items.length) return null;
  const visible = showAll ? items : items.slice(0, 3);
  const hidden = items.length - visible.length;

  const showLabel = t(`Show important reminders (${items.length})`, `查看重要提醒（${items.length}）`);
  return createPortal(collapsed ? (
    <button
      type="button"
      className="fixed right-4 top-20 z-40 inline-flex items-center gap-2 rounded-full border border-saffron/40 bg-cloud px-4 py-2.5 text-sm font-semibold text-ink shadow-panel transition hover:bg-mist"
      aria-label={showLabel}
      aria-expanded={false}
      onClick={() => setCollapsed(false)}
    >
      <BellRing className="h-4 w-4 text-saffron" aria-hidden />
      <Bi en="Important reminders" zh="重要提醒" />
      <span className="rounded-full bg-saffron/15 px-2 text-saffron">{items.length}</span>
    </button>
  ) : (
    <section
      className="fixed right-4 top-20 z-40 flex max-h-[min(calc(var(--screen)-6rem),420px)] w-[calc(100%-2rem)] max-w-[400px] flex-col overflow-hidden rounded-xl border border-saffron/40 bg-cloud text-ink shadow-panel"
      aria-label={t("From important senders", "来自重要发件人")}
      onKeyDown={(event) => { if (event.key === "Escape") setCollapsed(true); }}
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-line/70 bg-saffron/5 px-4 py-3">
        <BellRing className="h-4 w-4 shrink-0 text-saffron" aria-hidden />
        <p className="eyebrow min-w-0 flex-1 text-saffron"><Bi en="From important senders" zh="来自重要发件人" /></p>
        <span className="text-xs font-semibold text-saffron" aria-live="polite">{items.length}</span>
        <button className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-steel transition hover:bg-mist hover:text-ink" type="button" onClick={() => setCollapsed(true)} aria-label={t("Collapse important reminders", "收起重要提醒")}>
          <X className="h-4 w-4" aria-hidden />
        </button>
      </div>
      <ul className="min-h-0 space-y-3 overflow-y-auto overscroll-contain p-4 [scrollbar-gutter:stable] [scrollbar-width:thin]">
        {visible.map((task) => <ReminderRow key={task.id} task={task} busy={seenMutation.isPending} onOpen={() => onOpen(task.id)} onSeen={() => seenMutation.mutate(task.id)} />)}
      </ul>
      {hidden > 0 ? (
        <button type="button" className="shrink-0 border-t border-line/70 px-4 py-2.5 text-left text-xs font-semibold text-saffron hover:bg-mist" onClick={() => setShowAll(true)}>
          {t(`+${hidden} more`, `另有 ${hidden} 条`)}
        </button>
      ) : null}
    </section>
  ), document.body);
}

function ReminderRow({ task, busy, onOpen, onSeen }: { task: Task; busy: boolean; onOpen: () => void; onSeen: () => void }) {
  const label = task.important_sender?.label || "";
  const sender = senderDisplay(task.evidence[0]).name;
  const senderPart = label || sender;
  return (
    <li className="flex items-center gap-2">
      <button type="button" className="min-w-0 flex-1 text-left text-sm text-ink transition hover:underline" title={task.title} onClick={onOpen}>
        <span className="block truncate font-semibold">{t("From ", "来自 ")}{senderPart}{sender && label ? ` (${sender})` : ""}</span>
        <span className="mt-0.5 block line-clamp-2 [overflow-wrap:anywhere]">{task.title}</span>
      </button>
      <button type="button" className="inline-flex shrink-0 items-center gap-1 rounded-full border border-saffron/40 px-2 py-0.5 text-[12px] font-semibold text-saffron transition hover:bg-saffron/15 disabled:opacity-50" disabled={busy} onClick={onSeen}>
        <Check className="h-3 w-3" aria-hidden /> {t("Seen", "已读")}
      </button>
    </li>
  );
}
