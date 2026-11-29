import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, Globe2, RotateCcw, SlidersHorizontal } from "lucide-react";
import { useState } from "react";

import { Bi } from "../../components/Bilingual";
import { fetchAiStatus, resetAiUsage } from "../../lib/api";
import { dateLocale, t } from "../../lib/i18n";
import type { AiImageEngine, AiStatus } from "../../types/api";
import { EngineSettings } from "./EngineSettings";

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });

/** Which engine turns messages into tasks, and what it has cost lately. */
export function ExtractionEngine() {
  const query = useQuery({ queryKey: ["ai-status"], queryFn: fetchAiStatus, refetchInterval: 60000 });
  const status = query.data;
  const [editing, setEditing] = useState(false);
  // Nothing usable yet (no key for the chosen API, local model not installed): say so instead of naming an engine.
  const unset = status ? !status.text.ready : false;
  return (
    <section aria-label={t("Task extraction engine", "任务提取引擎")} className="surface mb-6 rounded-xl p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="kicker"><Bi en="Task extraction" zh="任务提取" /></p>
        {status ? <EngineBadge status={status} /> : null}
      </div>
      {query.isLoading ? <p className="mt-4 text-sm text-steel">{t("Checking the extraction engine...", "正在检查提取引擎…")}</p> : null}
      {query.isError ? <p className="mt-4 text-sm text-berry" role="alert">{t("The extraction engine status is unavailable.", "无法获取提取引擎状态。")}</p> : null}
      {status ? (
        <div className="mt-4 grid gap-6 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
          <div className="min-w-0">
            <div className="flex items-center gap-3">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-mist text-ink">
                {unset ? <SlidersHorizontal className="h-5 w-5" aria-hidden /> : status.text.kind === "api" ? <Globe2 className="h-5 w-5" aria-hidden /> : <Cpu className="h-5 w-5" aria-hidden />}
              </span>
              <div className="min-w-0">
                <h2 className="display text-[22px] leading-7">{unset ? t("No engine in use", "尚未启用任何引擎") : status.text.label}</h2>
                <p className="truncate text-[13px] text-faint">{unset
                  ? t("Add an API key, or install the local model", "添加 API 密钥，或安装本地模型")
                  : [status.text.model, status.text.host || t("on this machine", "本机运行")].filter(Boolean).join(" · ")}</p>
              </div>
            </div>
            <p className="mt-4 max-w-xl text-[14px] leading-6 text-steel">
              {unset
                ? t("TaskFlow cannot read messages until an engine is set up. Open Switch engine below: paste an API key, or install the local model under Local.",
                  "设置好引擎之前，TaskFlow 无法读取消息。点下方\"切换引擎\"：粘贴一个 API 密钥，或在\"本地\"里安装本地模型。")
                : status.text.judges_relevance && status.text.kind === "local"
                ? t("Runs on this machine; messages never leave it. The model decides what counts as a task.", "在本机运行，消息不会离开本机。由模型判断哪些内容算作任务。")
                : status.text.judges_relevance
                ? t(`Messages are sent to ${status.text.host || "the provider"}. The model decides what counts as a task and works out dates; the rule-based email filter is not used.`, `消息会发送到 ${status.text.host || "模型服务商"}。由模型判断哪些内容算作任务并推算日期，不使用基于规则的邮件过滤。`)
                : t("Runs entirely on this machine. A rule-based email filter removes ads, codes and notifications before extraction.", "完全在本机运行。提取前会用基于规则的邮件过滤器去除广告、验证码和通知。")}
            </p>
            <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-3">
              <div>
                <dt className="eyebrow text-[11px]"><Bi en="Images" zh="图片识别" /></dt>
                <dd className="value mt-1 text-[14px]">{unset && !status.vision.separate ? t("Not in use", "未启用") : imageLabel(status.vision)}{status.vision.separate && !status.vision.ready ? <span className="ml-1 text-berry">· {t("API key missing", "缺少 API 密钥")}</span> : null}</dd>
              </div>
              <div>
                <dt className="eyebrow text-[11px]"><Bi en="Last extraction" zh="最近一次" /></dt>
                <dd className="value mt-1 text-[14px]">{status.usage.last_run_at ? new Date(status.usage.last_run_at).toLocaleString(dateLocale(), { dateStyle: "medium", timeStyle: "short" }) : t("None yet", "暂无")}</dd>
              </div>
            </dl>
          </div>
          <UsageGrid status={status} />
        </div>
      ) : null}
      {status?.usage.last_failure ? (
        <p className="mt-4 rounded-lg border border-berry/30 bg-berry/5 px-3 py-2 text-[13.5px] text-ink" role="alert">
          <span className="font-semibold text-berry">{t("Last extraction failed", "最近一次提取失败")}</span>
          {" · "}{new Date(status.usage.last_failure.at).toLocaleString(dateLocale(), { dateStyle: "medium", timeStyle: "short" })}
          <span className="mt-0.5 block text-steel">{status.usage.last_failure.message}</span>
        </p>
      ) : null}
      <div className="mt-5 border-t border-line/70 pt-4">
        {editing ? <EngineSettings onClose={() => setEditing(false)} /> : (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-paper/50 px-4 py-3">
            <p className="min-w-0 text-[14px] text-steel">
              <span className="eyebrow mr-2 text-[11px]"><Bi en="Current engine" zh="当前引擎" /></span>
              {status && unset ? <span className="font-semibold text-ink">{t("None yet", "暂无")}</span> : status ? (
                <span className="font-semibold text-ink">{status.text.label}{status.text.model ? ` · ${status.text.model}` : ""} <span className="font-normal text-faint">({status.text.kind === "api" ? "API" : t("local model", "本地模型")})</span></span>
              ) : "—"}
              <span className="mt-0.5 block text-[12.5px] text-faint">{t("Switch between DeepSeek, GPT and Claude with your own API key, or download a model that runs on your computer.", "可在 DeepSeek、GPT、Claude 之间切换（使用你自己的 API 密钥），或下载在你电脑上运行的本地模型。")}</span>
            </p>
            <button type="button" className="primary-button" onClick={() => setEditing(true)} aria-expanded={false}>
              <SlidersHorizontal className="h-4 w-4" aria-hidden />{t("Switch engine (API / local model)", "切换引擎（API / 本地模型）")}
            </button>
          </div>
        )}
        {editing ? (
          <button type="button" className="secondary-button mt-3" onClick={() => setEditing(false)} aria-expanded>
            {t("Close", "收起")}
          </button>
        ) : null}
      </div>
    </section>
  );
}

function imageLabel(vision: AiImageEngine) {
  if (vision.provider === "off") return t("Not read", "不识别");
  if (vision.provider === "ocr") return `${t("Local OCR", "本地 OCR")} · ${t("free", "免费")}`;
  if (vision.label === "Not installed") return t("Local OCR not installed", "本地 OCR 未安装");
  if (vision.kind === "none") return t("Not enabled", "未启用");
  if (vision.kind !== "api") return `${vision.label} · ${t("local", "本地")}`;
  return vision.separate ? `${vision.label} · ${vision.model}` : `${vision.label} · ${t("same as text", "同文字引擎")}`;
}

function EngineBadge({ status }: { status: AiStatus }) {
  const ready = status.text.ready;
  if (!ready) {
    return (
      <span className="inline-flex items-center gap-1.5 text-[13px] text-berry">
        <span className="h-2 w-2 rounded-full bg-berry" aria-hidden />{t("Not set up", "未设置")}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`pill ${status.text.kind === "api" ? "bg-sea/10 text-sea" : "bg-mist text-steel"}`}>{status.text.kind === "api" ? "API" : t("Local model", "本地模型")}</span>
      <span className={`inline-flex items-center gap-1.5 text-[13px] ${ready ? "text-steel" : "text-berry"}`}>
        <span className={`h-2 w-2 rounded-full ${ready ? "bg-sea" : "bg-berry"}`} aria-hidden />
        {ready ? t("Ready", "就绪") : status.text.kind === "api" ? t("API key missing", "缺少 API 密钥") : t("Not available", "不可用")}
      </span>
    </span>
  );
}

type Usage = AiStatus["usage"];

function spend(tokens: Usage["tokens"], cost: number) {
  const total = tokens.prompt_cache_hit_tokens + tokens.prompt_cache_miss_tokens + tokens.completion_tokens;
  return total ? `${compact.format(total)} ${t("tokens", "令牌")} · US$${cost.toFixed(cost < 1 ? 3 : 2)}` : "";
}

/** Images a separate engine read are billed on their own; those sent with the text are part of the text cost. */
function imageUsage(images: Usage["images"]) {
  if (!images.read) return t("None read yet", "暂无");
  const separate = spend(images.tokens, images.estimated_cost_usd);
  const parts = [t(`${images.read} read`, `已读 ${images.read} 张`)];
  if (separate) parts.push(separate);
  if (images.read_with_text) parts.push(t(`${images.read_with_text} counted in text`, `${images.read_with_text} 张计入文字`));
  if (!separate && images.read > images.read_with_text) parts.push(t("local OCR, free", "本地 OCR，免费"));
  return parts.join(" · ");
}

function UsageGrid({ status }: { status: AiStatus }) {
  const { usage } = status;
  const client = useQueryClient();
  const reset = useMutation({ mutationFn: resetAiUsage, onSuccess: (data) => client.setQueryData(["ai-status"], data) });
  const since = new Date(usage.since).toLocaleDateString(dateLocale(), { day: "numeric", month: "short" });
  const tokens = usage.tokens.prompt_cache_hit_tokens + usage.tokens.prompt_cache_miss_tokens + usage.tokens.completion_tokens;
  const cells: Array<[string, string, string]> = [
    ["Extractions", "提取次数", `${usage.runs}${usage.failed ? t(` (${usage.failed} still failing)`, `（${usage.failed} 条仍失败）`) : ""}`],
    ["Cache hit", "缓存命中", usage.cache_hit_rate === null ? "—" : `${Math.round(usage.cache_hit_rate * 100)}%`],
    ["Tokens", "令牌", tokens ? compact.format(tokens) : "—"],
    ["Est. cost", "估算费用", tokens ? `US$${usage.estimated_cost_usd.toFixed(usage.estimated_cost_usd < 1 ? 3 : 2)}` : "—"],
  ];
  return (
    <div className="min-w-0 rounded-xl bg-paper/50 p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="eyebrow text-[11px]">{usage.reset_at ? <Bi en={`Since ${since}`} zh="自重置起" /> : <Bi en={`Last ${usage.days} days`} zh={`近 ${usage.days} 天`} />}</p>
        <button type="button" className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[12.5px] text-faint transition hover:bg-mist hover:text-ink disabled:opacity-50"
          disabled={reset.isPending} onClick={() => reset.mutate()} title={t("Start the statistics again from now. No data is deleted.", "从现在起重新统计，不会删除任何数据。")}>
          <RotateCcw className="h-3 w-3" aria-hidden />{t("Reset", "重置")}
        </button>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-4">
        {cells.map(([en, zh, value]) => (
          <div key={en} className="min-w-0">
            <dt className="eyebrow text-[11px]"><Bi en={en} zh={zh} /></dt>
            <dd className="figure mt-1.5 truncate text-[24px]">{value}</dd>
          </div>
        ))}
      </dl>
      <dl className="mt-4 grid gap-1.5 border-t border-line/70 pt-3 text-[13px]" aria-label={t("Usage by kind", "按类型的用量")}>
        <div className="flex items-baseline justify-between gap-3">
          <dt className="text-steel">{t("Text and PDFs", "文字和 PDF")}</dt>
          <dd className="truncate text-ink tabular-nums">{spend(usage.text.tokens, usage.text.estimated_cost_usd) || "—"}</dd>
        </div>
        <div className="flex items-baseline justify-between gap-3">
          <dt className="text-steel">{t("Images", "图片")}</dt>
          <dd className="truncate text-ink tabular-nums">{imageUsage(usage.images)}</dd>
        </div>
      </dl>
    </div>
  );
}
