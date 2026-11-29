import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, RefreshCw, Sparkles, UploadCloud } from "lucide-react";
import { type ChangeEvent, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Bi } from "../../components/Bilingual";
import { ErrorState } from "../../components/StateViews";
import { TaskTiming } from "../../components/TaskDisplay";
import { useTimeZone } from "../../app/useTimeZone";
import { dateLocale, t } from "../../lib/i18n";
import { fetchImport, fetchImports, importFile, importText, retryImport } from "../../lib/api";
import { isImportPending, refreshWorkQueries } from "../../lib/workQueries";
import { reviewReasonLabel } from "../../lib/reviewReasons";
import { priorityClass, priorityLabel, sourceClass, statusClass, statusLabel } from "../../lib/styles";
import type { ImportSourceType, ProcessingStatus, Task, TextImportResult } from "../../types/api";

const statusTitles: Record<ProcessingStatus, string> = {
  get received() { return t("Source saved", "来源已保存"); },
  get queued() { return t("Queued", "排队中"); },
  get processing() { return t("Processing", "处理中"); },
  get retrying() { return t("Retrying", "重试中"); },
  get processed() { return t("Completed", "已完成"); },
  get ignored() { return t("No actionable tasks", "没有可执行的任务"); },
  get failed() { return t("Failed", "失败"); },
};

const exampleText =
  "Hi Sam,\nCould you send me the revised budget by Friday 5pm? It's urgent.\nAlso, please prepare the launch checklist before next Tuesday's review.\nThanks, Alice";

const statusTone: Record<ProcessingStatus, string> = {
  received: "bg-saffron/10 text-saffron border-saffron/40", queued: "bg-saffron/10 text-saffron border-saffron/40",
  processing: "bg-mist text-steel border-line", retrying: "bg-saffron/10 text-saffron border-saffron/40",
  processed: "bg-sea/10 text-sea border-sea/30", ignored: "bg-mist text-faint border-line", failed: "bg-berry/10 text-berry border-berry/30",
};

export function ImportPage() {
  const queryClient = useQueryClient();
  const [sourceType, setSourceType] = useState<ImportSourceType>("email");
  const [subject, setSubject] = useState("");
  const [content, setContent] = useState("");
  const [contentFormat, setContentFormat] = useState<"text" | "icalendar">("text");
  const [params, setParams] = useSearchParams();
  const selectedId = Number(params.get("import")) || null;
  const [fileError, setFileError] = useState("");
  const [fileName, setFileName] = useState("");
  const [readingFile, setReadingFile] = useState(false);
  const [attachment, setAttachment] = useState<File | null>(null);
  const [attachmentError, setAttachmentError] = useState("");
  const requestKey = useRef<{ fingerprint: string; id: string } | null>(null);
  const fileGeneration = useRef(0);
  const observed = useRef<{ id: number; pending: boolean } | null>(null);
  const history = useQuery({ queryKey: ["imports"], queryFn: fetchImports });
  const detail = useQuery({
    queryKey: ["import", selectedId], queryFn: () => fetchImport(selectedId!), enabled: selectedId !== null,
    refetchInterval: (query) => query.state.data && isImportPending(query.state.data.processing_status) ? 2000 : 60000,
  });
  const mutation = useMutation({
    mutationFn: importText,
    onSuccess: async (data) => {
      queryClient.setQueryData(["import", data.raw_item_id], data);
      setParams({ import: String(data.raw_item_id) });
      requestKey.current = null;
      await refreshWorkQueries(queryClient);
    },
  });
  const retry = useMutation({
    mutationFn: retryImport,
    onSuccess: async (data) => {
      queryClient.setQueryData(["import", data.raw_item_id], data);
      await refreshWorkQueries(queryClient);
    },
    onError: () => { void detail.refetch(); },
  });
  const result = detail.data;
  useEffect(() => {
    if (!result) return;
    const pending = isImportPending(result.processing_status);
    const wasPending = observed.current?.id === result.raw_item_id && observed.current.pending;
    observed.current = { id: result.raw_item_id, pending };
    if (wasPending && !pending) void refreshWorkQueries(queryClient);
  }, [queryClient, result]);
  useEffect(() => () => { fileGeneration.current += 1; }, []);

  async function readTextFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    const generation = ++fileGeneration.current;
    setFileError("");
    setFileName(file.name);
    if (!/\.(txt|md|eml|ics)$/i.test(file.name)) { setFileError(t("Choose a text or .ics calendar file.", "请选择文本文件或 .ics 日历文件。")); return; }
    if (file.size > 1024 * 1024) { setFileError(t("Choose a text file smaller than 1 MB.", "请选择小于 1 MB 的文本文件。")); return; }
    setReadingFile(true);
    try {
      const text = await file.text();
      if (generation !== fileGeneration.current) return;
      if (text.length > 100000) throw new Error("Text is too long.");
      setContent(text);
      setContentFormat(/\.ics$/i.test(file.name) ? "icalendar" : "text");
      setSubject((current) => current || file.name.replace(/\.[^.]+$/, "").slice(0, 255));
    } catch {
      if (generation === fileGeneration.current) setFileError(t("Could not read this file. Choose a text file with no more than 100,000 characters.", "无法读取此文件。请选择不超过 100,000 个字符的文本文件。"));
    } finally {
      if (generation === fileGeneration.current) setReadingFile(false);
    }
  }

  const fileMutation = useMutation({
    mutationFn: importFile,
    onSuccess: async (data) => {
      queryClient.setQueryData(["import", data.raw_item_id], data);
      setParams({ import: String(data.raw_item_id) });
      setAttachment(null);
      await refreshWorkQueries(queryClient);
    },
  });

  function readAttachmentFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setAttachmentError("");
    const okType = /\.(pdf|png|jpe?g|gif|webp)$/i.test(file.name) || /^(application\/pdf|image\/(png|jpeg|gif|webp))$/.test(file.type);
    if (!okType) {
      setAttachment(null);
      setAttachmentError(t("Choose a PDF or image file.", "请选择 PDF 或图片文件。"));
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      setAttachment(null);
      setAttachmentError(t("Choose a file smaller than 8 MB.", "请选择小于 8 MB 的文件。"));
      return;
    }
    setAttachment(file);
  }

  const canSubmit = content.trim().length > 0 && content.length <= 100000 && !mutation.isPending && !readingFile;
  const canSubmitFile = Boolean(attachment) && !fileMutation.isPending;

  return (
    <section className="grid min-h-[calc(var(--screen)-232px)] gap-5 xl:grid-cols-[minmax(0,520px)_minmax(0,1fr)]">
      <div className="surface h-fit rounded-lg p-6">
        <div className="mb-6 flex items-center gap-3">
          <div className="grid h-11 w-11 place-items-center rounded-lg bg-mist text-sea">
            <UploadCloud className="h-5 w-5" aria-hidden />
          </div>
          <div>
            <p className="kicker"><Bi en="New import" zh="新导入" /></p>
            <h2 className="display mt-1.5 text-[24px] leading-[1.1]">{t("Import a message", "导入一条消息")}</h2>
          </div>
        </div>

        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (attachment) {
              if (!canSubmitFile) return;
              fileMutation.mutate({ file: attachment, subject: subject.trim(), content: content.trim() });
              return;
            }
            if (!canSubmit) return;
            const payload = { source_type: sourceType, subject: subject.trim(), content: content.trim(), content_format: contentFormat };
            const fingerprint = JSON.stringify(payload);
            if (requestKey.current?.fingerprint !== fingerprint) requestKey.current = { fingerprint, id: crypto.randomUUID() };
            mutation.mutate({ ...payload, request_id: requestKey.current!.id });
          }}
        >
          <label className="block">
            <span className="field-label">{t("Source", "来源")}</span>
            <select className="field" value={sourceType} onChange={(event) => setSourceType(event.target.value as ImportSourceType)}>
              <option value="email">{t("Email", "邮件")}</option>
              <option value="chat">{t("Chat", "聊天")}</option>
              <option value="meeting">{t("Meeting note", "会议记录")}</option>
              <option value="gmail">Gmail</option>
              <option value="outlook">Outlook</option>
              <option value="teams">Teams</option>
              <option value="slack">Slack</option>
            </select>
          </label>

          <label className="block">
            <span className="field-label">{t("Subject", "主题")}</span>
            <input
              className="field"
              value={subject}
              maxLength={255}
              onChange={(event) => setSubject(event.target.value)}
              placeholder={t("Optional title", "可选标题")}
            />
          </label>

          <div>
            <span className="field-label">{t("Source file", "来源文件")}</span>
            <label className="flex cursor-pointer items-center gap-3 rounded-lg border border-dashed border-line bg-paper px-3 py-2.5 transition hover:border-steel/50">
              <input className="sr-only" aria-label={t("Source file", "来源文件")} type="file" accept=".txt,.md,.eml,.ics,text/plain,text/markdown,message/rfc822,text/calendar" onChange={(event) => void readTextFile(event)} />
              <span className="secondary-button pointer-events-none min-h-8 px-2.5 text-xs">{t("Choose file", "选择文件")}</span>
              <span className="min-w-0 truncate text-sm text-steel">{fileName || t(".txt, .md, .eml or .ics, up to 1 MB", ".txt、.md、.eml 或 .ics，最大 1 MB")}</span>
            </label>
          </div>
          <div>
            <span className="field-label">{t("Attachment", "附件")}</span>
            <label className="flex cursor-pointer items-center gap-3 rounded-lg border border-dashed border-line bg-paper px-3 py-2.5 transition hover:border-steel/50">
              <input className="sr-only" aria-label={t("PDF or image attachment", "PDF 或图片附件")} type="file" accept=".pdf,.png,.jpg,.jpeg,.gif,.webp,application/pdf,image/png,image/jpeg,image/gif,image/webp" onChange={(event) => void readAttachmentFile(event)} />
              <span className="secondary-button pointer-events-none min-h-8 px-2.5 text-xs">{t("Choose file", "选择文件")}</span>
              <span className="min-w-0 truncate text-sm text-steel">{attachment ? `${attachment.name} · ${formatBytes(attachment.size)}` : t("PDF or image, up to 8 MB", "PDF 或图片，最大 8 MB")}</span>
            </label>
          </div>
          <label className="block">
            <span className="field-label">{t("Format", "格式")}</span>
            <select className="field" value={contentFormat} onChange={(event) => setContentFormat(event.target.value as "text" | "icalendar")}>
              <option value="text">{t("Text", "文本")}</option><option value="icalendar">iCalendar (.ics)</option>
            </select>
          </label>

          <label className="block">
            <span className="field-label">{t("Content", "内容")}</span>
            <textarea
              className="min-h-[280px] w-full resize-y rounded-lg border border-line bg-cloud px-3 py-3 text-sm leading-6 outline-none focus:border-sea"
              value={content}
              maxLength={100000}
              onChange={(event) => { fileGeneration.current += 1; setReadingFile(false); setContent(event.target.value); }}
              placeholder={t("Paste an email, a chat message or meeting notes...", "粘贴邮件、聊天消息或会议记录……")}
            />
          </label>

          {fileError ? <ErrorState message={fileError} /> : null}
          {attachmentError ? <ErrorState message={attachmentError} /> : null}
          {mutation.isError ? <ErrorState message={mutation.error.message} /> : null}
          {fileMutation.isError ? <ErrorState message={fileMutation.error.message} /> : null}
          <div className="flex flex-wrap gap-2">
            <button className="primary-button" type="submit" disabled={!canSubmit && !canSubmitFile}>
              <Sparkles className="h-4 w-4" aria-hidden />
              {mutation.isPending || fileMutation.isPending ? t("Saving source...", "正在保存来源……") : t("Generate tasks", "生成任务")}
            </button>
            <button
              className="secondary-button"
              type="button"
              onClick={() => {
                setSubject("Manual import demo");
                setContent(exampleText);
                setContentFormat("text");
              }}
            >
              {t("Use example", "使用示例")}
            </button>
          </div>
        </form>
        <section className="mt-5 border-t border-line pt-4">
          <h2 className="kicker mb-3"><Bi en="Recent imports" zh="最近导入" /></h2>
          {history.isError ? <ErrorState message={history.error.message} onRetry={() => void history.refetch()} /> : null}
          {history.data?.length === 0 ? <p className="text-sm text-steel">{t("No imports yet.", "暂无导入记录。")}</p> : null}
          <div className="-mx-2 max-h-80 space-y-0.5 overflow-y-auto">
            {history.data?.map((item) => <button key={item.raw_item_id} type="button" className={`flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-left text-sm transition hover:bg-mist ${selectedId === item.raw_item_id ? "bg-mist ring-1 ring-line" : ""}`}
              onClick={() => { retry.reset(); setParams({ import: String(item.raw_item_id) }); }}>
              <span className="min-w-0 truncate font-medium" title={item.subject}>{item.subject || t(`Import #${item.raw_item_id}`, `导入 #${item.raw_item_id}`)}</span>
              <span className={`pill shrink-0 ${statusTone[item.processing_status]}`}>{statusTitles[item.processing_status]}</span>
            </button>)}
          </div>
        </section>
      </div>

      <ImportResultPanel result={result} isPending={detail.isFetching && !result} error={detail.error}
        onRefresh={() => void detail.refetch()} selectedId={selectedId}
        onRetry={() => retry.mutate(selectedId!)} retrying={retry.isPending} retryError={retry.error} />
    </section>
  );
}

function ImportResultPanel({ result, isPending, error, onRefresh, selectedId, onRetry, retrying, retryError }: {
  result: TextImportResult | undefined; isPending: boolean; error: Error | null; onRefresh: () => void;
  selectedId: number | null; onRetry: () => void; retrying: boolean; retryError: Error | null;
}) {
  return (
    <div className="surface min-w-0 rounded-lg p-6" aria-live="polite">
      <div className="mb-6 flex items-center justify-between gap-3">
        <div>
          <p className="kicker"><Bi en="Result" zh="结果" /></p>
          <h2 className="display mt-1.5 text-[24px] leading-[1.1]">{error ? t("Status unavailable", "状态不可用") : result ? statusTitles[result.processing_status] : selectedId ? t("Loading status", "正在加载状态") : t("Ready to import", "准备导入")}</h2>
        </div>
        {selectedId ? <button className="icon-button" type="button" title={t("Refresh import status", "刷新导入状态")} aria-label={t("Refresh import status", "刷新导入状态")} onClick={onRefresh}><RefreshCw className="h-4 w-4" aria-hidden /></button> : null}
      </div>

      {isPending ? <div className="rounded-lg border border-line bg-mist p-4 text-sm font-medium text-steel">{t("Loading import status...", "正在加载导入状态……")}</div> : null}
      {result && !error ? <p className="mb-3 break-words text-sm text-steel">{result.subject} · #{result.raw_item_id}</p> : null}
      {error ? <ErrorState message={error.message} onRetry={onRefresh} /> : null}
      {!isPending && !error && !result ? (
        <div className="grid min-h-[320px] place-items-center rounded-lg border border-dashed border-line bg-paper/70 p-6 text-center">
          <div>
            <FileText className="mx-auto h-9 w-9 text-steel" aria-hidden />
            <p className="mt-3 font-semibold">{t("No import yet", "暂无导入")}</p>
            <p className="mt-1 max-w-sm text-sm leading-6 text-steel">{t("Generated tasks will appear here with their source and due date.", "生成的任务及其来源和截止日期将显示在这里。")}</p>
          </div>
        </div>
      ) : null}
      {result?.processing_error && !error ? <ErrorState message={result.processing_error} /> : null}
      {result && isImportPending(result.processing_status) && !error ? <p className="mb-4 text-sm text-steel">{t("Your source is saved. Processing is not complete yet.", "来源已保存，处理尚未完成。")}</p> : null}
      {result?.processing_status === "processed" && !error ? <p className="mb-4 text-sm text-steel">{t(`${result.tasks.length} active tasks linked to this import.`, `此导入关联了 ${result.tasks.length} 个有效任务。`)}</p> : null}
      {result?.processing_status === "ignored" && !error ? (
        <div className="rounded-lg border border-line bg-mist p-4 text-sm text-steel">{t("No actionable task was found. The original text was still saved for review.", "未发现可执行的任务。原文仍已保存，可供查看。")}</div>
      ) : null}
      {result?.filtering_reason && !error ? <p className="mb-4 text-sm text-steel">{t(`Filtered: ${result.filtering_reason}. The original email is saved; no new tasks were generated.`, `已过滤：${result.filtering_reason}。原始邮件已保存，未生成新任务。`)}</p> : null}
      {result?.queue_pending && result.processing_status === "failed" && !error ? (
        <p className="mt-2 text-sm text-steel">
          {result.error_stage === "extraction" && result.next_retry_at
            ? t(`TaskFlow will retry automatically at ${retryTime(result.next_retry_at)}. You can also retry now.`, `TaskFlow 将在 ${retryTime(result.next_retry_at)} 自动重试，你也可以现在手动重试。`)
            : t("Queue recovery is pending. Processing will resume when the queue is available.", "队列正在等待恢复，队列可用后将继续处理。")}
        </p>
      ) : null}
      {retryError ? <ErrorState message={retryError.message} /> : null}
      {result?.can_retry && !error ? <button className="secondary-button my-3" type="button" disabled={retrying} onClick={onRetry}><RefreshCw className="h-4 w-4" aria-hidden />{retrying ? t("Retrying...", "正在重试……") : t("Retry processing", "重试处理")}</button> : null}

      {!error && result?.source_provider === "zoom" && result.event_type === "meeting_transcript" ? <section aria-label={t("Meeting transcript summary", "会议转写摘要")} className="mb-4 rounded-lg border border-line bg-mist p-4">
        <h3 className="kicker"><Bi en="Meeting transcript summary" zh="会议转写摘要" /></h3>
        <p className="mt-2 text-sm text-steel">{t("Selected excerpts from the Zoom transcript. Review the linked tasks and their source evidence before acting.", "以下为 Zoom 转写的节选内容。请先查看关联任务及其来源证据，再采取行动。")}</p>
        <p className="mt-3 whitespace-pre-wrap break-words text-sm leading-6">{(result.processing_status === "processed" || result.processing_status === "ignored") && result.transcript_summary
          ? result.transcript_summary
          : isImportPending(result.processing_status) ? t("The transcript is saved. Its summary will appear when processing completes.", "转写已保存，处理完成后将显示摘要。")
          : t("A transcript summary is not available for this processing attempt.", "本次处理未生成转写摘要。")}</p>
      </section> : null}

      <div className="space-y-3">
        {!error && result?.tasks.map((task) => (
          <GeneratedTask key={task.id} task={task} />
        ))}
      </div>
      {!error && result?.attempts.length ? <details className="mt-5 border-t border-line pt-3"><summary className="cursor-pointer text-sm font-semibold">{t(`Processing attempts (${result.attempts.length})`, `处理记录（${result.attempts.length}）`)}</summary>
        <ol className="mt-3 space-y-3 text-sm">{result.attempts.map((attempt) => <li key={attempt.id} className="break-words"><p className="font-medium">{attempt.status} · {attempt.provider}/{attempt.model}</p>{attempt.error_message ? <p className="text-berry">{attempt.error_message}</p> : null}</li>)}</ol>
      </details> : null}
      {!error && result?.deliveries?.length ? <details className="mt-3 border-t border-line pt-3"><summary className="cursor-pointer text-sm font-semibold">{t(`Queue attempts (${result.deliveries.length})`, `队列记录（${result.deliveries.length}）`)}</summary>
        <ol className="mt-3 space-y-3 text-sm">{result.deliveries.map((delivery) => <li key={delivery.id} className="break-words"><p className="font-medium">#{delivery.metadata.attempt} · {delivery.action === "import_queue_failed" ? t("Failed", "失败") : t("Sent", "已发送")}</p>{delivery.metadata.message ? <p className="text-berry">{delivery.metadata.message}</p> : null}</li>)}</ol>
      </details> : null}

      {result ? (
        <div className="mt-5 flex flex-wrap gap-2">
          <Link className="secondary-button" to="/tasks">
            {t("Open tasks", "打开任务")}
          </Link>
          <Link className="secondary-button" to="/calendar">
            {t("Open calendar", "打开日历")}
          </Link>
        </div>
      ) : null}
    </div>
  );
}

function GeneratedTask({ task }: { task: Task }) {
  const { timeZone } = useTimeZone();
  const provider = task.source?.provider;
  return (
    <article className="rounded-lg border border-line bg-cloud p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className={["pill", priorityClass[task.priority]].join(" ")}>{priorityLabel[task.priority]}</span>
        <span className={["pill", statusClass[task.status]].join(" ")}>{statusLabel[task.status]}</span>
        {provider ? <span className={["pill", sourceClass[provider]].join(" ")}>{provider}</span> : null}
      </div>
      <h3 className="text-[15.5px] font-semibold tracking-[-0.01em]">{task.title}</h3>
      {task.description ? <p className="mt-2 text-sm leading-6 text-steel">{task.description}</p> : null}
      {task.starts_at || task.due_at || task.due_date ? <div className="mt-3 font-medium text-ink"><TaskTiming task={task} timeZone={timeZone} includeDate /></div> : null}
      {task.status === "needs_review" ? task.review_reasons.map((reason) => <p key={reason} className="mt-2 break-words text-sm text-saffron">{reviewReasonLabel(reason)}</p>) : null}
    </article>
  );
}

function retryTime(value: string) {
  return new Date(value).toLocaleTimeString(dateLocale(), { hour: "2-digit", minute: "2-digit" });
}

function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}
