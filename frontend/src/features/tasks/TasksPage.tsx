import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, CopyCheck, Filter, GitMerge, RefreshCw, Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { Bi } from "../../components/Bilingual";
import { EmptyState, ErrorState, LoadingState } from "../../components/StateViews";
import { TimeConflictDetails, TaskSourceLine, TaskTiming } from "../../components/TaskDisplay";
import { ImportantReminderStrip } from "./ImportantReminderStrip";
import { KeepAnywayButton, MeetingReviewDialog } from "./MeetingReview";
import { ACKNOWLEDGEABLE_REASONS, meetingsNeedingReview, useKeptOverlaps } from "./reviewQueue";
import { isOverdueTask, isPastTask, scheduleLabel, senderDisplay } from "../../lib/taskDisplay";
import { useTimeZone } from "../../app/useTimeZone";
import { useTaskDeletion } from "../../app/taskDeletion";
import { currentLanguage, t } from "../../lib/i18n";
import { fetchTasks, patchTaskStatus, resolveDuplicateCandidate } from "../../lib/api";
import { refreshWorkQueries } from "../../lib/workQueries";
import { reviewReasonLabel } from "../../lib/reviewReasons";
import { priorityClass, priorityLabel, statusClass, statusLabel } from "../../lib/styles";
import type { DuplicateResolution, DuplicateTaskSummary, Priority, Provider, Task, TaskStatus } from "../../types/api";

const selectableStatuses: TaskStatus[] = ["todo", "needs_review", "completed"];
const priorities: Array<"" | Priority> = ["", "urgent", "high", "normal"];
const priorityColumns: Priority[] = ["urgent", "high", "normal"];
const priorityDot: Record<Priority, string> = { urgent: "bg-berry", high: "bg-saffron", normal: "bg-sea" };
const priorityTint: Record<Priority, string> = { urgent: "bg-berry/[0.06]", high: "bg-saffron/[0.08]", normal: "bg-sea/[0.06]" };
const priorityText: Record<Priority, string> = { urgent: "text-berry", high: "text-saffron", normal: "text-sea" };
const providers = ["gmail", "outlook", "teams", "slack", "zoom"] satisfies Provider[];
const providerLabel: Record<Provider, string> = { gmail: "Gmail", outlook: "Outlook", teams: "Teams", slack: "Slack", zoom: "Zoom" };

export function TasksPage() {
  const deletion = useTaskDeletion();
  const [params] = useSearchParams();
  const [filters, setFilters] = useState({ priority: "", source: "" });
  const [selectedId, setSelectedId] = useState<number | null>(() => {
    const fromUrl = Number(params.get("task"));
    return fromUrl > 0 ? fromUrl : null;
  });
  const detailRef = useRef<HTMLElement>(null);
  const selectTask = (id: number) => {
    setSelectedId(id);
    // Below the side-by-side breakpoint the detail sits under the board; bring it into view.
    if (typeof window.matchMedia === "function" && !window.matchMedia("(min-width: 1400px)").matches) {
      requestAnimationFrame(() => detailRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }));
    }
  };
  const [reviewing, setReviewing] = useState(false);
  const keptOverlaps = useKeptOverlaps();
  const { timeZone } = useTimeZone();
  const [collapsedTodo, setCollapsedTodo] = useState<Partial<Record<Priority, boolean>>>({});
  const [expandedCompleted, setExpandedCompleted] = useState<Partial<Record<Priority, boolean>>>({});
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: ["tasks", filters], queryFn: () => fetchTasks(filters), refetchInterval: 60000, placeholderData: keepPreviousData });
  const selected = useMemo(() => {
    const active = query.data?.filter((task) => task.status !== "dismissed");
    return active?.find((task) => task.id === selectedId) ?? active?.find((task) => task.status !== "completed") ?? active?.[0] ?? null;
  }, [query.data, selectedId]);
  const mutation = useMutation({
    mutationFn: ({ id, status }: { id: number; status: TaskStatus }) => patchTaskStatus(id, status),
    onSettled: () => refreshWorkQueries(queryClient),
  });
  const duplicateMutation = useMutation({
    mutationFn: ({ id, action, targetId }: { id: number; action: DuplicateResolution; targetId: number }) => resolveDuplicateCandidate(id, action, targetId),
    onSuccess: async (result) => {
      setSelectedId(result.target_task.id);
    },
    onSettled: () => refreshWorkQueries(queryClient),
  });

  if (query.isLoading) return <LoadingState label={t("Loading tasks", "正在加载任务")} />;
  if (query.isError) return <ErrorState message={query.error.message} onRetry={() => void query.refetch()} />;

  const tasks = query.data?.filter((task) => task.status !== "dismissed") ?? [];
  const visiblePriorities = filters.priority ? ([filters.priority] as Priority[]) : priorityColumns;
  const actionable = tasks.filter((task) => task.status === "todo" || task.status === "needs_review").length;
  const urgent = tasks.filter((task) => task.priority === "urgent" || task.priority === "high").length;
  const meetingReview = meetingsNeedingReview(tasks, keptOverlaps);

  return (
    <>
      <ImportantReminderStrip onOpen={selectTask} />
      <div className="grid min-h-[calc(var(--screen)-232px)] gap-5 min-[1400px]:grid-cols-[minmax(0,1fr)_360px]">
      <section className="min-w-0">
        <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-stretch gap-3">
            <div className="min-w-[150px] rounded-2xl bg-ink px-5 py-4 text-paper shadow-panel">
              <p className="text-[11.5px] uppercase tracking-[0.09em] text-paper/70"><Bi en="Open" zh="待办" /></p>
              <p className="figure mt-2 text-[44px]">{actionable}</p>
            </div>
            <SummaryStat label="Due soon" zh="将到期" value={urgent} tone={urgent ? "text-saffron" : ""} />
            {meetingReview.length ? (
              <button type="button" onClick={() => setReviewing(true)} title={t("Review meeting times", "确认会议时间")}
                className="min-w-[150px] rounded-2xl border border-saffron/40 bg-saffron/10 px-5 py-4 text-left shadow-soft transition hover:border-saffron/70 hover:bg-saffron/15">
                <p className="eyebrow whitespace-nowrap text-saffron"><Bi en="Meetings to review" zh="会议待确认" /></p>
                <p className="mt-2 flex items-baseline gap-3"><span className="figure text-[44px] text-saffron">{meetingReview.length}</span><span className="text-[13px] font-semibold text-saffron">{t("Review →", "去处理 →")}</span></p>
              </button>
            ) : <SummaryStat label="Meetings to review" zh="会议待确认" value={0} />}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="eyebrow mr-1 flex items-center gap-1.5"><Filter className="h-3.5 w-3.5" aria-hidden /><Bi en="Filter" zh="筛选" /></span>
            <select
              className="toolbar-control w-40 rounded-full"
              aria-label={t("Filter by priority", "按优先级筛选")}
              value={filters.priority}
              onChange={(event) => setFilters((current) => ({ ...current, priority: event.target.value }))}
            >
              {priorities.map((value) => (
                <option key={value || "all"} value={value}>
                  {value ? priorityLabel[value] : t("All priorities", "全部优先级")}
                </option>
              ))}
            </select>
            <select
              className="toolbar-control w-40 rounded-full"
              aria-label={t("Filter by source", "按来源筛选")}
              value={filters.source}
              onChange={(event) => setFilters((current) => ({ ...current, source: event.target.value }))}
            >
              <option value="">{t("All sources", "全部来源")}</option>
              {providers.map((provider) => (
                <option key={provider} value={provider}>
                  {providerLabel[provider]}
                </option>
              ))}
            </select>
          </div>
        </div>

        {tasks.length === 0 ? (
          <EmptyState title={t("No tasks match this view", "没有符合当前筛选的任务")} />
        ) : (
          <div className="overflow-x-auto pb-2">
            <div
              className={["grid gap-3", visiblePriorities.length === 1 ? "min-w-0" : "min-w-[660px]"].join(" ")}
              style={{ gridTemplateColumns: visiblePriorities.map((priority) => tasks.some((task) => task.priority === priority && task.status !== "completed") ? "minmax(0, 1.6fr)" : "minmax(15rem, 1fr)").join(" ") }}
            >
              {visiblePriorities.map((priority) => (
                <TaskColumn
                  key={priority}
                  priority={priority}
                  tasks={tasks.filter((task) => task.priority === priority)}
                  selectedId={selected?.id ?? null}
                  onSelect={selectTask}
                  todoExpanded={!collapsedTodo[priority]}
                  onToggleTodo={() => setCollapsedTodo((current) => ({ ...current, [priority]: !current[priority] }))}
                  completedExpanded={Boolean(expandedCompleted[priority])}
                  onToggleCompleted={() => setExpandedCompleted((current) => ({ ...current, [priority]: !current[priority] }))}
                />
              ))}
            </div>
          </div>
        )}
      </section>

      <aside ref={detailRef} className="surface min-w-0 scroll-mt-5 rounded-xl p-6 min-[1400px]:sticky min-[1400px]:top-5 min-[1400px]:max-h-[calc(var(--screen)-40px)] min-[1400px]:overflow-y-auto">
        {mutation.isError ? <ErrorState message={t(`Could not update task #${mutation.variables.id}. ${mutation.error.message}`, `无法更新任务 #${mutation.variables.id}。${mutation.error.message}`)} /> : null}
        {duplicateMutation.isError ? <ErrorState message={duplicateMutation.error.message} /> : null}
        {deletion.isError ? <ErrorState message={t("Could not delete the task. Please try again.", "删除失败，请重试。")} /> : null}
        {selected ? (
          <TaskDetail
            task={selected}
            isSaving={mutation.isPending || deletion.isPending}
            onStatusChange={(status) => mutation.mutate({ id: selected.id, status })}
            onDelete={() => deletion.mutate(selected.id)}
            resolvingDuplicate={duplicateMutation.isPending}
            onResolveDuplicate={(id, action, targetId) => duplicateMutation.mutate({ id, action, targetId })}
          />
        ) : (
          <EmptyState title={t("Select a task", "请选择一个任务")} />
        )}
      </aside>
      {reviewing ? <MeetingReviewDialog items={meetingReview} timeZone={timeZone} onClose={() => setReviewing(false)} /> : null}
      </div>
    </>
  );
}

function SummaryStat({ label, zh, value, tone = "" }: { label: string; zh: string; value: number; tone?: string }) {
  return (
    <div className="surface min-w-[130px] rounded-2xl px-5 py-4">
      <p className="eyebrow whitespace-nowrap"><Bi en={label} zh={zh} /></p>
      <p className={`figure mt-2 text-[44px] ${tone}`}>{value}</p>
    </div>
  );
}

function TaskColumn({
  priority,
  tasks,
  selectedId,
  onSelect,
  todoExpanded,
  onToggleTodo,
  completedExpanded,
  onToggleCompleted,
}: {
  priority: Priority;
  tasks: Task[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  todoExpanded: boolean;
  onToggleTodo: () => void;
  completedExpanded: boolean;
  onToggleCompleted: () => void;
}) {
  const openTasks = tasks.filter((task) => task.status === "todo" || task.status === "needs_review");
  const completedTasks = tasks.filter((task) => task.status === "completed");
  const zh = currentLanguage() === "zh";
  return (
    <section className={`min-h-[520px] min-w-0 rounded-2xl p-3 ${priorityTint[priority]}`}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-xl bg-cloud px-4 py-3 shadow-soft">
        <span className="inline-flex min-w-0 items-baseline gap-2 whitespace-nowrap" title={priority === "urgent" ? t("Due within 24 hours, overdue, or flagged most urgent. Explicit AI urgency takes precedence.", "24 小时内到期、已逾期或被标记为最紧急。AI 明确判断的紧急程度优先。") : priority === "high" ? t("Due in more than 24 hours and within 72 hours.", "24 小时后、72 小时内到期。") : t("No deadline, more than 72 hours remaining, or explicitly assessed as unimportant.", "无截止时间、剩余时间超过 72 小时，或被明确评估为不重要。")}><span className={`h-2.5 w-2.5 self-center rounded-full ${priorityDot[priority]}`} aria-hidden /><span className={`text-[17px] font-semibold capitalize tracking-[-0.01em] ${priorityText[priority]}`}>{priorityLabel[priority]}</span>{zh ? <span className="text-[12.5px] text-faint" aria-hidden="true">{`${priority[0].toUpperCase()}${priority.slice(1)}`}</span> : null}</span>
        <span className="flex items-baseline gap-1.5" title={t("Open tasks", "待办任务")}><span className="figure text-[24px]">{openTasks.length}</span><span className="eyebrow text-[11px]">{t("open", "待办")}</span></span>
      </div>
      <div className="grid gap-3">
        <CollapsibleLane label={t("Todo", "待办")} count={openTasks.length} expanded={todoExpanded} onToggle={onToggleTodo}>
          {openTasks.map((task) => <TaskCard key={task.id} task={task} selected={selectedId === task.id} onSelect={() => onSelect(task.id)} />)}
        </CollapsibleLane>
        <CollapsibleLane label={t("Completed", "已完成")} count={completedTasks.length} expanded={completedExpanded} onToggle={onToggleCompleted} compact>
          {completedTasks.map((task) => <TaskCard key={task.id} task={task} selected={selectedId === task.id} onSelect={() => onSelect(task.id)} />)}
        </CollapsibleLane>
      </div>
    </section>
  );
}

function CollapsibleLane({
  label,
  count,
  expanded,
  onToggle,
  compact = false,
  children,
}: {
  label: string;
  count: number;
  expanded: boolean;
  onToggle: () => void;
  compact?: boolean;
  children: ReactNode;
}) {
  return (
    <section>
      <button
        type="button"
        className="eyebrow mb-2 flex min-h-8 w-full items-center justify-between rounded-lg px-1 transition hover:bg-cloud"
        onClick={onToggle}
      >
        <span className="inline-flex items-center gap-1.5">
          {expanded ? <ChevronDown className="h-3.5 w-3.5" aria-hidden /> : <ChevronRight className="h-3.5 w-3.5" aria-hidden />}
          {label}
          <CountBubble value={count} />
        </span>
      </button>
      {expanded ? (
        <div className="grid gap-3">
          {count ? children : <p className={["px-1 text-[13px] text-faint", compact ? "py-1" : "py-3"].join(" ")}>{t("Nothing here", "暂无内容")}</p>}
        </div>
      ) : null}
    </section>
  );
}

function CountBubble({ value }: { value: number }) {
  return (
    <span className="inline-grid h-5 min-w-5 place-items-center rounded-full bg-cloud px-1.5 text-[12.5px] font-semibold leading-none text-steel ring-1 ring-line">
      {value}
    </span>
  );
}

function TaskCard({ task, selected, onSelect }: { task: Task; selected: boolean; onSelect: () => void }) {
  const { timeZone } = useTimeZone();
  const evidence = task.evidence[0];
  const done = task.status === "completed";
  const past = isPastTask(task, timeZone);
  const overdue = isOverdueTask(task, timeZone);
  return (
    <article
      onClick={(event) => { if (!(event.target as HTMLElement).closest("a, button, dialog")) onSelect(); }}
      className={[
        "group w-full min-w-0 cursor-pointer overflow-hidden rounded-xl border bg-cloud p-4 text-left shadow-soft transition hover:border-ink/20",
        past ? "text-steel" : "",
        selected ? "border-sea/50 ring-4 ring-sea/10" : "border-line/70",
      ].join(" ")}
    >
      <button type="button" onClick={onSelect} className="block w-full min-w-0 text-left" aria-label={t(`Select task: ${task.title}`, `选择任务：${task.title}`)}>
      {task.status !== "todo" || task.duplicate_candidates.length || task.important_sender ? <div className="mb-2.5 flex flex-wrap items-center gap-2">
        {task.status !== "todo" ? <span className={`pill ${statusClass[task.status]}`}>{statusLabel[task.status]}</span> : null}
        {task.important_sender?.label ? <span className="pill border-sea/30 bg-sea/10 text-sea">{task.important_sender.label}</span> : null}
        {task.duplicate_candidates.length ? <span className="pill border-berry/30 text-berry">{t("Possible duplicate", "疑似重复")}</span> : null}
      </div> : null}
      <h2 className={["line-clamp-2 text-[15.5px] font-semibold leading-6 tracking-[-0.01em] [overflow-wrap:anywhere]", done ? "line-through" : ""].join(" ")} title={task.title}>{task.title}</h2>
      {task.description || evidence?.excerpt ? <p className="mt-1.5 line-clamp-2 text-[14px] leading-5 text-steel [overflow-wrap:anywhere]">{task.description || evidence?.excerpt}</p> : null}
      <div className={["mt-3 text-[14px]", overdue ? "text-berry" : "text-steel"].join(" ")}><TaskTiming task={task} timeZone={timeZone} includeDate /></div>
      </button>
      <TaskSourceLine evidence={task.evidence} createdByAI={task.created_by_ai} />
      {overdue || (task.created_by_ai && Number(task.confidence) > 0) ? <div className="mt-3 flex items-center justify-between gap-3">
        <span className="eyebrow text-[11px] text-berry">{overdue ? t("Overdue", "已逾期") : ""}</span>
        {task.created_by_ai && Number(task.confidence) > 0 ? <span className="eyebrow text-[11px]" title={t("Extraction confidence", "提取置信度")}>{t(`${Math.round(Number(task.confidence) * 100)}% match`, `匹配度 ${Math.round(Number(task.confidence) * 100)}%`)}</span> : null}
      </div> : null}
    </article>
  );
}

function TaskDetail({
  task,
  isSaving,
  onStatusChange,
  onDelete,
  resolvingDuplicate,
  onResolveDuplicate,
}: {
  task: Task;
  isSaving: boolean;
  onStatusChange: (status: TaskStatus) => void;
  onDelete: () => void;
  resolvingDuplicate: boolean;
  onResolveDuplicate: (id: number, action: DuplicateResolution, targetId: number) => void;
}) {
  const { timeZone } = useTimeZone();
  const [decision, setDecision] = useState<{ id: number; action: "merge" | "use_as_update"; target: DuplicateTaskSummary } | null>(null);
  const sender = senderDisplay(task.evidence[0]);
  const senderText = sender.isZoom ? t("Zoom meeting", "Zoom 会议") : sender.isSelf ? t("You", "你") : sender.name ? `${sender.name}${sender.email ? ` \u00b7 ${sender.email}` : ""}` : t("None", "无");
  return (
    <div>
      <div className="mb-5 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <span className={`pill ${statusClass[task.status]}`}>{statusLabel[task.status]}</span>
            {task.priority !== "normal" ? <span className={`pill ${priorityClass[task.priority]}`}>{priorityLabel[task.priority]}</span> : null}
          </div>
          <h2 className="display break-words text-[24px] leading-[1.15]">{task.title}</h2>
          <div className="mt-2 text-steel"><TaskTiming task={task} timeZone={timeZone} includeDate /></div>
          <TaskSourceLine evidence={task.evidence} createdByAI={task.created_by_ai} />
          <TimeConflictDetails interpretation={task.time_interpretation} />
        </div>
        <DeleteTaskButton key={task.id} disabled={isSaving} onDelete={onDelete} />
      </div>

      <label className="block">
        <span className="field-label"><Bi en="Status" zh="状态" /></span>
        <select
          className="toolbar-control w-full"
          aria-label={t("Status", "状态")}
          value={task.status}
          disabled={isSaving}
          onChange={(event) => onStatusChange(event.target.value as TaskStatus)}
        >
          {selectableStatuses.map((value) => (
            <option key={value} value={value}>
              {statusLabel[value]}
            </option>
          ))}
        </select>
      </label>

      <dl className="mt-6 grid grid-cols-2 gap-x-6 gap-y-5 border-t border-line pt-5">
        <div className="min-w-0">
          <dt className="eyebrow text-[11px]"><Bi en="Assignee" zh="负责人" /></dt>
          <dd className="value mt-1.5 [overflow-wrap:anywhere]">{task.assignee || t("Unassigned", "未分配")}</dd>
        </div>
        <div className="min-w-0">
          <dt className="eyebrow text-[11px]"><Bi en="Source" zh="来源" /></dt>
          <dd className="value mt-1.5 [overflow-wrap:anywhere]">{Array.from(new Set(task.evidence.map((item) => item.source_label))).join(t(", ", "、")) || t("None", "无")}</dd>
        </div>
        <div className="col-span-2 min-w-0">
          <dt className="eyebrow text-[11px]"><Bi en="Sender" zh="发件人" /></dt>
          <dd className="value mt-1.5 [overflow-wrap:anywhere]">{senderText}</dd>
        </div>
        <div className="col-span-2 min-w-0">
          <dt className="eyebrow text-[11px]"><Bi en="Confidence" zh="置信度" /></dt>
          <dd className="value mt-1.5">{task.created_by_ai && Number(task.confidence) > 0 ? `${Math.round(Number(task.confidence) * 100)}%` : t("Added manually", "手动添加")}</dd>
        </div>
      </dl>

      {task.review_reasons.some((reason) => reason !== "conflicting_time_statements") ? (
        <div className="mt-6 rounded-lg border border-saffron/40 bg-saffron/10 p-4">
          <p className="eyebrow text-saffron"><Bi en="Review needed" zh="待确认" /></p>
          <ul className="mt-2 space-y-1 text-sm text-ink">
            {task.review_reasons.filter((reason) => reason !== "conflicting_time_statements").map((reason) => <li key={reason}>{reviewReasonLabel(reason)}</li>)}
          </ul>
          {task.review_reasons.some((reason) => ACKNOWLEDGEABLE_REASONS.has(reason)) ? <KeepAnywayButton task={task} className="mt-3" /> : null}
        </div>
      ) : null}

      {task.duplicate_candidates.length ? (
        <section className="mt-6 border-t border-berry/30 pt-4">
          <p className="eyebrow text-berry"><Bi en="Possible duplicate" zh="疑似重复" /></p>
          <div className="mt-3 grid gap-3">
            {task.duplicate_candidates.map((match) => (
              <div key={match.id} className="rounded-lg border border-berry/30 bg-cloud p-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="break-words text-sm font-semibold text-ink">#{match.other_task.id} {match.other_task.title}</p>
                    <p className="mt-1 text-xs text-steel">
                      {scheduleLabel(match.other_task, timeZone, true)}
                    </p>
                  </div>
                  <span className="pill border-berry/30 bg-berry/10 text-berry">{Math.round(Number(match.score) * 100)}%</span>
                </div>
                <p className="mt-2 text-xs leading-5 text-berry">{match.reasons.map(duplicateReasonLabel).join(" · ")}</p>
                <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3 min-[1400px]:grid-cols-1">
                  <button className="secondary-button justify-center" type="button" disabled={resolvingDuplicate} onClick={() => onResolveDuplicate(match.id, "keep_both", task.id)}>
                    <CopyCheck className="h-4 w-4" aria-hidden /> {t("Keep both", "保留两者")}
                  </button>
                  <button className="secondary-button justify-center" type="button" title={t(`Keep #${match.other_task.id} and its schedule; combine evidence from #${task.id}`, `保留 #${match.other_task.id} 及其日程；合并 #${task.id} 的证据`)} disabled={resolvingDuplicate} onClick={() => setDecision({ id: match.id, action: "merge", target: match.other_task })}>
                    <GitMerge className="h-4 w-4" aria-hidden /> {t(`Merge into #${match.other_task.id}`, `合并到 #${match.other_task.id}`)}
                  </button>
                  <button className="primary-button justify-center" type="button" title={t(`Keep ID #${match.other_task.id}; replace its content and schedule with #${task.id}`, `保留 ID #${match.other_task.id}；用 #${task.id} 替换其内容和日程`)} disabled={resolvingDuplicate} onClick={() => setDecision({ id: match.id, action: "use_as_update", target: match.other_task })}>
                    <RefreshCw className="h-4 w-4" aria-hidden /> {t(`Update #${match.other_task.id}`, `更新 #${match.other_task.id}`)}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <section className="mt-6 border-t border-line pt-5">
        <p className="eyebrow mb-3"><Bi en="Source message" zh="来源消息" />{task.evidence.length > 1 ? ` · ${task.evidence.length}` : ""}</p>
        {task.evidence.length ? (
          <div className="space-y-3">
            {task.evidence.map((item) => (
              // One card per source: which message (subject), who sent it, then the sentence the task came from.
              <article key={item.id} className="rounded-lg border border-line/70 bg-paper/40 p-4" title={t(`Source #${item.raw_item}`, `来源 #${item.raw_item}`)}>
                <h3 className="break-words text-[15px] font-semibold leading-6 text-ink">{item.raw_item_subject || t("Untitled message", "无标题消息")}</h3>
                <TaskSourceLine evidence={[item]} />
                {item.excerpt ? (
                  <>
                    <p className="mt-4 text-[11px] font-medium uppercase tracking-[0.08em] text-faint">{t("Task found in", "任务出自这句话")}</p>
                    <blockquote className="mt-1.5 whitespace-pre-wrap break-words border-l-2 border-sea/50 pl-3 text-[14.5px] leading-7 text-ink">{item.excerpt}</blockquote>
                  </>
                ) : null}
              </article>
            ))}
          </div>
        ) : <p className="text-sm text-steel">{t("No source message available", "暂无来源消息")}</p>}
      </section>
      {decision ? <DuplicateResolutionDialog source={task} target={decision.target} action={decision.action} onCancel={() => setDecision(null)} onConfirm={() => { onResolveDuplicate(decision.id, decision.action, decision.target.id); setDecision(null); }} /> : null}
    </div>
  );
}

/** Removes a task from the board (status "dismissed"); the source message and evidence are kept. */
function DeleteTaskButton({ disabled, onDelete }: { disabled: boolean; onDelete: () => void }) {
  const [confirming, setConfirming] = useState(false);
  if (!confirming) {
    return (
      <button type="button" className="grid h-9 w-9 shrink-0 place-items-center rounded-md text-faint transition hover:bg-berry/10 hover:text-berry disabled:opacity-50"
        disabled={disabled} onClick={() => setConfirming(true)} aria-label={t("Delete task", "删除任务")} title={t("Delete task", "删除任务")}>
        <Trash2 className="h-4 w-4" aria-hidden />
      </button>
    );
  }
  return (
    <div className="flex shrink-0 items-center gap-1.5" role="group" aria-label={t("Confirm delete", "确认删除")}>
      <button type="button" className="rounded-md px-2.5 py-1.5 text-[13px] text-steel transition hover:bg-mist" onClick={() => setConfirming(false)}>{t("Cancel", "取消")}</button>
      <button type="button" className="rounded-md bg-berry px-2.5 py-1.5 text-[13px] font-medium text-paper transition hover:bg-berry/90 disabled:opacity-50"
        disabled={disabled} onClick={onDelete}>{t("Delete", "删除")}</button>
    </div>
  );
}

function DuplicateResolutionDialog({ source, target, action, onCancel, onConfirm }: {
  source: Task; target: DuplicateTaskSummary; action: "merge" | "use_as_update"; onCancel: () => void; onConfirm: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const { timeZone } = useTimeZone();
  const updating = action === "use_as_update";
  const schedule = (task: DuplicateTaskSummary) => scheduleLabel(task, timeZone, true);
  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog ref={dialogRef} aria-labelledby="duplicate-decision-title" onCancel={onCancel} className="max-h-[calc(var(--screen)*0.9)] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-xl border border-line bg-cloud p-6 text-ink shadow-panel backdrop:bg-ink/40 backdrop:backdrop-blur-sm">
      <h2 id="duplicate-decision-title" className="display text-[22px] leading-7">{updating ? t("Update task", "更新任务") : t("Merge tasks", "合并任务")}</h2>
      <div className="rule mt-3" aria-hidden />
      <dl className="mt-4 grid gap-4 text-sm">
        <div><dt className="font-semibold text-sea">{t(`Retain #${target.id}`, `保留 #${target.id}`)}</dt><dd className="mt-1 break-words">{target.title}</dd><dd className="mt-1 text-steel">{schedule(target)}</dd></div>
        <div><dt className="font-semibold text-berry">{t(`Archive #${source.id}`, `归档 #${source.id}`)}</dt><dd className="mt-1 break-words">{source.title}</dd><dd className="mt-1 text-steel">{schedule(source)}</dd></div>
      </dl>
      <p className="mt-4 text-sm">{updating ? t(`Replace #${target.id}'s content and schedule with #${source.id}.`, `用 #${source.id} 替换 #${target.id} 的内容和日程。`) : t(`Keep #${target.id}'s content and schedule.`, `保留 #${target.id} 的内容和日程。`)}{t(" Combine evidence from both tasks.", "合并两个任务的证据。")}</p>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className="secondary-button" onClick={onCancel}>{t("Cancel", "取消")}</button>
        <button type="button" className="primary-button" onClick={onConfirm}><GitMerge className="h-4 w-4" aria-hidden />{updating ? t("Confirm update", "确认更新") : t("Confirm merge", "确认合并")}</button>
      </div>
    </dialog>
  );
}

function duplicateReasonLabel(reason: string): string {
  const labels: Record<string, string> = {
    same_title: t("Same title", "标题相同"),
    similar_title: t("Similar title", "标题相似"),
    same_meeting_link: t("Same meeting link", "会议链接相同"),
    overlapping_meeting_time: t("Overlapping time", "时间重叠"),
    near_matching_meeting_time: t("Matching time", "时间相近"),
    same_meeting_date: t("Same date", "日期相同"),
    possible_reschedule: t("Possible reschedule", "可能已改期"),
    same_due_time: t("Same due time", "截止时间相同"),
    same_due_date: t("Same due date", "截止日期相同"),
  };
  return labels[reason] ?? reason.replaceAll("_", " ");
}
