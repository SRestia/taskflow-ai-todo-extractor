import { CalendarDays, Clock3, ExternalLink, FileText, Flag, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import type { TaskEvidence } from "../types/api";
import { t } from "../lib/i18n";
import { scheduleLabel, senderDisplay, sourceLink, sourceTimeZone } from "../lib/taskDisplay";
import type { TaskSchedule } from "../lib/taskDisplay";

export function TaskTiming({ task, timeZone, includeDate = false }: { task: TaskSchedule; timeZone: string; includeDate?: boolean }) {
  const originalZone = sourceTimeZone(task, timeZone);
  const Icon = task.starts_at ? Clock3 : task.due_at || task.due_date ? Flag : CalendarDays;
  return <div className="min-w-0 text-sm leading-5">
    <span className="flex items-start gap-1.5"><Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /><span className="min-w-0 break-words">{Array.isArray(task.time_interpretation?.time_conflict_evidence) && task.time_interpretation?.timezone_basis !== "user_confirmed" ? t("Time conflict · confirm time", "时间冲突 · 请确认时间") : scheduleLabel(task, timeZone, includeDate, !!originalZone)}</span></span>
    {originalZone && (task.starts_at || task.due_at) ? <span className="mt-0.5 block break-words pl-[22px] text-xs text-steel">({originalZone.replaceAll("_", " ")}: {scheduleLabel(task, originalZone, true, true)})</span> : null}
  </div>;
}

export function TimeConflictDetails({ interpretation }: { interpretation: Record<string, unknown> }) {
  const evidence = interpretation.time_conflict_evidence;
  if (interpretation.timezone_basis === "user_confirmed" || !Array.isArray(evidence) || !evidence.length) return null;
  return <section className="mt-3 rounded-lg border border-saffron/30 bg-saffron/10 p-3 text-sm" aria-label={t("Time conflict", "时间表述冲突")}>
    <p className="font-semibold text-ink">{t("Time conflict · confirmation needed", "时间表述冲突 · 需要确认")}</p>
    <p className="mt-1 text-steel">{t("The source gives competing times without a clear correction. No time has been scheduled. Check these statements, then set the correct time.", "来源给出了相互矛盾的时间，且没有明确更正。尚未安排日程，请核对以下原文后设置正确时间。")}</p>
    <ul className="mt-3 space-y-2">{evidence.filter((quote): quote is string => typeof quote === "string").map((quote, index) => <li key={index} className="border-l-2 border-saffron/50 pl-3"><blockquote className="whitespace-pre-wrap break-words text-ink">{quote}</blockquote></li>)}</ul>
  </section>;
}

export function TaskSourceLine({ evidence, createdByAI = true }: { evidence: TaskEvidence[]; createdByAI?: boolean }) {
  const [open, setOpen] = useState(false);
  const first = evidence[0];
  if (!first) return !createdByAI ? <p className="mt-2 text-xs text-steel">{t("Manually created", "手动创建")}</p> : null;
  const display = senderDisplay(first);
  const senderLabel = display.isZoom ? t("Zoom meeting", "Zoom 会议") : display.isSelf ? t("From you", "来自你") : display.name || t("Imported", "已导入");
  const showFrom = !display.isZoom && !display.isSelf && Boolean(display.name);
  const tooltip = display.email && !display.isSelf ? `${senderLabel} \u00b7 ${display.email}` : senderLabel;
  const text = `${senderLabel} \u00b7 ${first.source_label}`;
  const href = evidence.length === 1 ? sourceLink(first) : null;
  const content = <>
    <span className="flex min-w-0 items-start gap-1.5">
      {href ? <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden /> : <FileText className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />}
      <span className="min-w-0 line-clamp-2 [overflow-wrap:anywhere]" title={tooltip}>
        {showFrom ? <>{t("From ", "来自 ")}<strong>{senderLabel}</strong></> : <strong>{senderLabel}</strong>}
      </span>
      <span className="shrink-0 whitespace-nowrap">{" \u00b7 "}{first.source_label}</span>
    </span>
    {evidence.length > 1 ? <span className="mt-0.5 block pl-5">{t(`+${evidence.length - 1} sources`, `另有 ${evidence.length - 1} 个来源`)}</span> : null}
    {first.account?.email ? <span className="mt-0.5 line-clamp-2 pl-5 [overflow-wrap:anywhere]" title={first.account.email}>{first.account.email}</span> : null}
  </>;
  return <>
    {href ? <a className="mt-2 block w-fit min-w-0 max-w-full text-xs leading-5 text-sea hover:underline" href={href} target="_blank" rel="noopener noreferrer" title={t(`Open original message: ${text}`, `打开原始消息：${text}`)}>{content}</a> : <button type="button" className="mt-2 block w-fit min-w-0 max-w-full text-left text-xs leading-5 text-sea hover:underline" onClick={() => setOpen(true)} title={t(`View source evidence: ${text}`, `查看来源证据：${text}`)}>{content}</button>}
    {open ? <EvidenceDialog evidence={evidence} onClose={() => setOpen(false)} /> : null}
  </>;
}

function EvidenceDialog({ evidence, onClose }: { evidence: TaskEvidence[]; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => { const dialog = ref.current; dialog?.showModal(); return () => dialog?.close(); }, []);
  return <dialog ref={ref} aria-labelledby={id} onCancel={onClose} className="max-h-[calc(var(--screen)*0.85)] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-xl border border-line bg-cloud p-6 text-ink shadow-panel backdrop:bg-ink/40 backdrop:backdrop-blur-sm">
    <div className="flex items-center justify-between gap-3"><h2 id={id} className="display text-[22px] leading-7">{t("Source evidence", "来源证据")}</h2><button className="icon-button" type="button" onClick={onClose} aria-label={t("Close source evidence", "关闭来源证据")}><X className="h-4 w-4" aria-hidden /></button></div>
    {evidence.map((item) => <section key={item.id} className="mt-4 border-t border-line pt-4"><p className="[overflow-wrap:anywhere] font-semibold">{item.raw_item_subject || item.source_label}</p><p className="text-xs text-steel [overflow-wrap:anywhere]">{item.sender?.is_self ? t("From you", "来自你") : item.sender?.name || item.sender?.email || t("Imported", "已导入")}{" \u00b7 "}{item.source_label}{item.account?.email ? ` \u00b7 ${item.account.email}` : ""}</p>{sourceLink(item) ? <a className="text-xs text-sea hover:underline" href={sourceLink(item)!} target="_blank" rel="noopener noreferrer">{t("Open original message", "打开原始消息")}</a> : null}<p className="mt-2 whitespace-pre-wrap text-sm leading-6 [overflow-wrap:anywhere]">{item.excerpt}</p></section>)}
  </dialog>;
}
