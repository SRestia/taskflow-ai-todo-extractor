import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CalendarDays, CheckSquare, RotateCcw, Search, Star, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { useTimeZone } from "../../app/useTimeZone";
import { Bi } from "../../components/Bilingual";
import { TaskSourceLine, TaskTiming } from "../../components/TaskDisplay";
import { fetchDeletedTasks, restoreTask } from "../../lib/api";
import { dateLocale, t } from "../../lib/i18n";
import { dateKeyForInstant, todayKey } from "../../lib/timezone";
import { refreshWorkQueries } from "../../lib/workQueries";
import type { DeletedTask, Provider } from "../../types/api";

const providerLabel: Record<Provider, string> = { gmail: "Gmail", outlook: "Outlook", teams: "Teams", slack: "Slack", zoom: "Zoom" };
const GROUPS = [
  ["today", "Today", "今天"],
  ["yesterday", "Yesterday", "昨天"],
  ["week", "Earlier this week", "本周早些时候"],
  ["earlier", "Earlier", "更早"],
] as const;
type Group = (typeof GROUPS)[number][0];

/** Tasks the user deleted, grouped by when, each with a Restore button. */
export function BinPage() {
  const { timeZone } = useTimeZone();
  const query = useQuery({ queryKey: ["deleted-tasks"], queryFn: fetchDeletedTasks, refetchInterval: 60000 });
  const [search, setSearch] = useState("");
  const [source, setSource] = useState("");
  const tasks = useMemo(() => query.data ?? [], [query.data]);
  const today = todayKey(timeZone);
  const groupOf = (task: DeletedTask): Group => {
    const days = dayDiff(today, dateKeyForInstant(task.deleted_at, timeZone));
    return days <= 0 ? "today" : days === 1 ? "yesterday" : days < 7 ? "week" : "earlier";
  };
  const providers = [...new Set(tasks.flatMap((task) => task.evidence.map((item) => item.provider)))].filter((p): p is Provider => p in providerLabel);
  const needle = search.trim().toLocaleLowerCase();
  const visible = tasks.filter((task) =>
    (!needle || `${task.title} ${task.description}`.toLocaleLowerCase().includes(needle))
    && (!source || task.evidence.some((item) => item.provider === source)));
  const deletedToday = tasks.filter((task) => groupOf(task) === "today").length;
  const deletedThisWeek = tasks.filter((task) => groupOf(task) !== "earlier").length;

  return (
    <div className="flex min-h-[calc(var(--screen)-232px)] flex-col">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-wrap items-stretch gap-3">
          <div className="min-w-[150px] rounded-2xl bg-ink px-5 py-4 text-paper shadow-panel">
            <p className="text-[11.5px] uppercase tracking-[0.09em] text-paper/70"><Bi en="In the bin" zh="回收站中" /></p>
            <p className="figure mt-2 text-[44px]">{query.data ? tasks.length : "—"}</p>
          </div>
          <Stat label="Deleted today" zh="今天删除" value={deletedToday} />
          <Stat label="This week" zh="本周删除" value={deletedThisWeek} />
        </div>
        {tasks.length ? (
          <div className="flex flex-wrap items-center gap-2">
            <label className="relative">
              <span className="sr-only">{t("Search deleted tasks", "搜索已删除的任务")}</span>
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" aria-hidden />
              <input className="toolbar-control w-60 rounded-full pl-9" value={search} onChange={(event) => setSearch(event.target.value)} placeholder={t("Search deleted tasks", "搜索已删除的任务")} />
            </label>
            <select className="toolbar-control w-40 rounded-full" aria-label={t("Filter by source", "按来源筛选")} value={source} onChange={(event) => setSource(event.target.value)}>
              <option value="">{t("All sources", "全部来源")}</option>
              {providers.map((provider) => <option key={provider} value={provider}>{providerLabel[provider]}</option>)}
            </select>
          </div>
        ) : null}
      </div>

      {query.isLoading ? <div className="surface flex-1 rounded-xl p-8 text-sm text-steel">{t("Loading deleted tasks...", "正在加载已删除的任务…")}</div> : null}
      {query.isError ? (
        <div className="surface flex-1 rounded-xl p-8 text-sm text-berry" role="alert">
          {t("Deleted tasks are unavailable.", "无法加载已删除的任务。")}{" "}
          <button type="button" className="underline" onClick={() => void query.refetch()}>{t("Try again", "重试")}</button>
        </div>
      ) : null}
      {query.isSuccess && !tasks.length ? <EmptyBin /> : null}
      {tasks.length && !visible.length ? (
        <div className="surface flex flex-1 items-center justify-center rounded-xl p-8 text-sm text-steel">{t("No deleted tasks match this search.", "没有符合搜索条件的已删除任务。")}</div>
      ) : null}
      {visible.length ? (
        <section className="surface flex-1 overflow-hidden rounded-xl" aria-label={t("Deleted tasks", "已删除的任务")}>
          <div className="hidden grid-cols-[minmax(0,2.4fr)_minmax(0,1.3fr)_minmax(0,1.3fr)_minmax(0,1fr)_auto] gap-6 border-b border-line/70 px-6 py-3 lg:grid">
            {[["Task", "任务"], ["Was scheduled", "原日程"], ["Source", "来源"], ["Deleted", "删除时间"]].map(([en, zh]) => <p key={en} className="eyebrow text-[11px]"><Bi en={en} zh={zh} /></p>)}
            <span className="w-[112px]" aria-hidden />
          </div>
          {GROUPS.map(([key, en, zh]) => {
            const rows = visible.filter((task) => groupOf(task) === key);
            if (!rows.length) return null;
            return (
              <div key={key}>
                <p className="flex items-baseline gap-2 bg-paper/40 px-6 py-2.5 text-[12.5px] font-semibold text-steel">
                  {t(en, zh)}<span className="font-normal text-faint">{rows.length}</span>
                </p>
                <ul>{rows.map((task) => <BinRow key={task.id} task={task} />)}</ul>
              </div>
            );
          })}
        </section>
      ) : null}
    </div>
  );
}

function BinRow({ task }: { task: DeletedTask }) {
  const { timeZone } = useTimeZone();
  const client = useQueryClient();
  const restore = useMutation({
    mutationFn: () => restoreTask(task.id),
    onSuccess: () => {
      client.setQueryData<DeletedTask[]>(["deleted-tasks"], (current) => current?.filter((item) => item.id !== task.id));
      void refreshWorkQueries(client);
    },
  });
  const deleted = new Date(task.deleted_at);
  const scheduled = Boolean(task.due_at || task.due_date || task.starts_at);
  return (
    <li className="grid gap-3 border-t border-line/60 px-6 py-4 transition hover:bg-mist/40 lg:grid-cols-[minmax(0,2.4fr)_minmax(0,1.3fr)_minmax(0,1.3fr)_minmax(0,1fr)_auto] lg:items-center lg:gap-6" aria-label={task.title}>
      <div className="min-w-0">
        <p className="flex items-center gap-2 text-[15px] font-semibold leading-6 text-ink">
          <span className="line-through decoration-faint/60 [overflow-wrap:anywhere]">{task.title}</span>
          {task.is_starred ? <Star className="h-3.5 w-3.5 shrink-0 fill-saffron text-saffron" aria-label={t("Starred", "已标星")} /> : null}
        </p>
        {task.description ? <p className="mt-0.5 line-clamp-1 text-[13px] text-steel">{task.description}</p> : null}
      </div>
      <div className="min-w-0 text-steel">
        {scheduled ? <TaskTiming task={task} timeZone={timeZone} includeDate /> : <span className="text-[13px] text-faint">{t("No date", "无日期")}</span>}
      </div>
      <div className="min-w-0 text-[12.5px] text-faint"><TaskSourceLine evidence={task.evidence} createdByAI={task.created_by_ai} /></div>
      <p className="text-[13px] text-steel" title={deleted.toLocaleString(dateLocale(), { dateStyle: "full", timeStyle: "short", timeZone })}>
        <span className="lg:hidden">{t("Deleted ", "删除于 ")}</span>
        {deleted.toLocaleString(dateLocale(), { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone })}
      </p>
      <div className="flex flex-col items-start gap-1 lg:items-end">
        <button type="button" className="secondary-button w-[112px]" onClick={() => restore.mutate()} disabled={restore.isPending}>
          <RotateCcw className="h-4 w-4" aria-hidden />{restore.isPending ? t("Restoring", "恢复中") : t("Restore", "恢复")}
        </button>
        {restore.isError ? <p className="max-w-[260px] text-[12.5px] text-berry" role="alert">{restore.error.message}</p> : null}
      </div>
    </li>
  );
}

function EmptyBin() {
  return (
    <section className="surface flex flex-1 flex-col items-center justify-center rounded-xl px-8 py-16 text-center" aria-label={t("Deleted tasks", "已删除的任务")}>
      <span className="grid h-20 w-20 place-items-center rounded-full bg-mist text-steel"><Trash2 className="h-9 w-9" aria-hidden /></span>
      <h2 className="display mt-6 text-[26px] leading-8">{t("The bin is empty", "回收站是空的")}</h2>
      <p className="mt-2 max-w-md text-[14px] leading-6 text-steel">{t("Tasks you delete from Tasks, Calendar or Important land here. Nothing is lost: restore any of them with one click.", "你在任务、日历或重要事项中删除的任务都会来到这里，不会丢失，随时一键恢复。")}</p>
      <div className="mt-8 grid w-full max-w-2xl gap-3 sm:grid-cols-3">
        {[
          [CheckSquare, "Delete a task", "删除一个任务", "From its details on Tasks, Calendar or Important.", "在任务、日历或重要事项的详情里删除。"],
          [Trash2, "It waits here", "它会出现在这里", "With its schedule, source and star kept.", "日程、来源和星标都会保留。"],
          [RotateCcw, "Restore anytime", "随时恢复", "It returns exactly as it was.", "恢复后和删除前完全一样。"],
        ].map(([Icon, en, zh, enText, zhText]) => {
          const StepIcon = Icon as typeof Trash2;
          return (
            <div key={en as string} className="rounded-xl border border-line/70 bg-paper/40 px-4 py-4 text-left">
              <StepIcon className="h-4 w-4 text-steel" aria-hidden />
              <p className="mt-2 text-[13.5px] font-semibold text-ink">{t(en as string, zh as string)}</p>
              <p className="mt-0.5 text-[12.5px] leading-5 text-faint">{t(enText as string, zhText as string)}</p>
            </div>
          );
        })}
      </div>
      <div className="mt-8 flex flex-wrap justify-center gap-2">
        <Link to="/tasks" className="primary-button"><CheckSquare className="h-4 w-4" aria-hidden />{t("Go to Tasks", "前往任务")}<ArrowRight className="h-4 w-4" aria-hidden /></Link>
        <Link to="/calendar" className="secondary-button"><CalendarDays className="h-4 w-4" aria-hidden />{t("Calendar", "日历")}</Link>
      </div>
    </section>
  );
}

function Stat({ label, zh, value }: { label: string; zh: string; value: number }) {
  return (
    <div className="surface min-w-[130px] rounded-2xl px-5 py-4">
      <p className="eyebrow whitespace-nowrap"><Bi en={label} zh={zh} /></p>
      <p className="figure mt-2 text-[44px]">{value}</p>
    </div>
  );
}

function dayDiff(later: string, earlier: string) {
  return Math.round((Date.parse(`${later}T00:00:00Z`) - Date.parse(`${earlier}T00:00:00Z`)) / 86400000);
}
