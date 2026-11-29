import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CalendarDays, CheckCircle2, ListTodo, Star } from "lucide-react";
import { Link } from "react-router-dom";

import { useTimeZone } from "../../app/useTimeZone";
import { fetchTasks } from "../../lib/api";
import { todayKey } from "../../lib/timezone";
import { t, useLanguage } from "../../lib/i18n";
import { TaskListPanel } from "../tasks/TaskListPanel";

export function ImportantPage() {
  useLanguage();
  const { timeZone } = useTimeZone();
  const query = useQuery({
    queryKey: ["tasks", "important"],
    queryFn: () => fetchTasks({ is_starred: "true" }),
    refetchInterval: 60000,
  });
  const tasks = (query.data ?? []).filter((task) => task.is_starred && task.status !== "dismissed");
  const completed = tasks.filter((task) => task.status === "completed").length;

  return (
    <div className="flex min-h-[calc(var(--screen)-232px)] min-w-0 flex-col">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <dl className="grid w-full grid-cols-3 gap-3 sm:w-auto">
          {[
            { label: t("Starred", "已标星"), value: tasks.length, icon: Star, primary: true },
            { label: t("Open", "未完成"), value: tasks.length - completed, icon: ListTodo, primary: false },
            { label: t("Completed", "已完成"), value: completed, icon: CheckCircle2, primary: false },
          ].map(({ label, value, icon: Icon, primary }) => <div key={label} className={`min-w-0 rounded-xl border px-4 py-4 sm:min-w-[150px] sm:px-5 ${primary ? "border-ink bg-ink text-paper" : "border-line bg-cloud text-ink"}`}>
            <dt className={`flex items-center gap-2 text-[11px] uppercase tracking-[.08em] ${primary ? "text-paper/75" : "text-steel"}`}><Icon className="hidden h-3.5 w-3.5 shrink-0 sm:block" aria-hidden />{label}</dt>
            <dd className="figure mt-2 text-[36px] leading-none">{query.data ? value : "—"}</dd>
          </div>)}
        </dl>
        <Link to="/tasks" className="secondary-button"><ListTodo className="h-4 w-4" aria-hidden />{t("Browse tasks", "浏览任务")}<ArrowRight className="h-4 w-4" aria-hidden /></Link>
      </div>
      <TaskListPanel
        presentation="page"
        emptyState={<EmptyImportant />}
        date={todayKey(timeZone)}
        timeZone={timeZone}
        payload={undefined}
        importantTasks={tasks}
        isLoading={query.isLoading}
        error={query.error}
        onRetry={() => void query.refetch()}
      />
    </div>
  );
}

function EmptyImportant() {
  return <div className="surface flex min-h-[360px] flex-1 flex-col items-center justify-center rounded-xl px-5 py-12 text-center md:py-16">
    <span className="grid h-16 w-16 place-items-center rounded-2xl border border-saffron/25 bg-saffron/10 text-saffron"><Star className="h-8 w-8" strokeWidth={1.5} aria-hidden /></span>
    <h2 className="display mt-6 text-[26px] leading-8">{t("No important tasks yet", "还没有重要事项")}</h2>
    <p className="mt-3 max-w-md text-sm leading-6 text-steel">{t("Keep the tasks that matter in one place. In Calendar, open a task’s More actions menu and choose Mark as important.", "把值得关注的任务放在一起。在日历中打开任务的“更多操作”，选择“标为重要”。")}</p>
    <Link to="/calendar" className="primary-button mt-6"><CalendarDays className="h-4 w-4" aria-hidden />{t("Open Calendar", "打开日历")}<ArrowRight className="h-4 w-4" aria-hidden /></Link>
    <div className="mt-10 grid w-full max-w-3xl gap-4 border-t border-line pt-6 text-left sm:grid-cols-3">
      {[
        [t("Across every date", "跨日期查看"), t("Your starred tasks stay together, whenever they are due.", "无论截止日期是哪一天，星标任务都会集中显示。")],
        [t("Keep the context", "保留任务信息"), t("Schedules, sources and task actions are always available.", "日程、来源和任务操作都会保留。")],
        [t("Change your focus", "随时调整关注"), t("Remove a star anytime. The task stays in your workspace.", "随时取消星标，任务仍保留在工作区中。")],
      ].map(([title, body]) => <div key={title}><h3 className="text-sm font-semibold">{title}</h3><p className="mt-2 text-xs leading-5 text-steel">{body}</p></div>)}
    </div>
  </div>;
}
