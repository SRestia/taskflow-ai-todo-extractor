import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Cpu, Download, ExternalLink, FileText, Globe2, Image as ImageIcon, KeyRound } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";

import { fetchAiSettings, fetchLocalModel, fetchLocalOcr, installLocalModel, installLocalOcr, removeLocalModel, removeLocalOcr, updateAiSettings, verifyAiKey } from "../../lib/api";
import { t } from "../../lib/i18n";
import type { AddonStatus, AiImageChoice, AiProviderOption, AiSettings, AiSettingsUpdate } from "../../types/api";

type Mode = "api" | "local";
const gigabytes = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;

/**
 * Who reads messages and who reads images. Two tabs, API and Local, each with the same two cards:
 * "Text and PDFs" and "Images". Local holds only the two optional add-ons, Qwen3.5 and local OCR.
 */
export function EngineSettings({ onClose }: { onClose: () => void }) {
  const query = useQuery({ queryKey: ["ai-settings"], queryFn: fetchAiSettings });
  if (query.isLoading) return <p className="text-sm text-steel">{t("Loading engine settings...", "正在加载引擎设置…")}</p>;
  if (query.isError || !query.data) return <p className="text-sm text-berry" role="alert">{t("Engine settings are unavailable.", "无法加载引擎设置。")}</p>;
  return <SettingsForm settings={query.data} onClose={onClose} />;
}

function SettingsForm({ settings, onClose }: { settings: AiSettings; onClose: () => void }) {
  const [mode, setMode] = useState<Mode>(settings.provider === "qwen35" || settings.image_provider === "ocr" ? "local" : "api");
  return (
    <div className="rounded-xl border border-line/70 bg-paper/40 p-4">
      <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label={t("Engine type", "引擎类型")}>
        <ModeButton active={mode === "api"} onClick={() => setMode("api")} icon={<Globe2 className="h-5 w-5" aria-hidden />}
          title={t("API (default)", "API（默认）")} note={t("DeepSeek, GPT or Claude with your own key", "DeepSeek、GPT 或 Claude，用你自己的密钥")} />
        <ModeButton active={mode === "local"} onClick={() => setMode("local")} icon={<Cpu className="h-5 w-5" aria-hidden />}
          title={t("Local (private)", "本地（隐私）")} note={t("Runs on this computer; nothing is sent out", "在这台电脑上运行，内容不会发出去")} />
      </div>
      <CurrentChoice settings={settings} />
      {mode === "api" ? <ApiEngines settings={settings} onSaved={onClose} />
        : settings.local_enabled ? <LocalEngines settings={settings} /> : <LocalUnavailable />}
      <p className="mt-4 text-[12.5px] leading-5 text-faint">{t(
        "Only these engines are supported. API keys are encrypted on the server and only used for your own messages.",
        "只支持这几种引擎。API 密钥在服务器上加密保存，只用于处理你自己的消息。")}</p>
    </div>
  );
}

function ModeButton({ active, onClick, icon, title, note }: { active: boolean; onClick: () => void; icon: ReactNode; title: string; note: string }) {
  return (
    <button type="button" role="radio" aria-checked={active} onClick={onClick}
      className={`flex items-center gap-3 rounded-xl border px-4 py-3 text-left transition ${active ? "border-ink bg-cloud shadow-soft" : "border-line hover:border-steel/40"}`}>
      <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-lg ${active ? "bg-ink text-paper" : "bg-mist text-ink"}`}>{icon}</span>
      <span className="min-w-0">
        <span className="block text-[15px] font-semibold text-ink">{title}</span>
        <span className="block text-[12.5px] text-faint">{note}</span>
      </span>
    </button>
  );
}

/** Whether the chosen text engine can run: an API with a key, or the installed local model. */
function textReady(settings: AiSettings) {
  if (settings.provider === "qwen35") return settings.local_model_status === "ready";
  const option = settings.providers.find((item) => item.id === settings.provider);
  return Boolean(option && option.kind === "api" && option.key_source !== "none");
}

/** One line that says what is in use right now, whichever tab is open; "none yet" when nothing can run. */
function CurrentChoice({ settings }: { settings: AiSettings }) {
  const ready = textReady(settings);
  const none = t("none yet", "暂无");
  const text = ready ? settings.providers.find((item) => item.id === settings.provider)?.label ?? settings.provider : none;
  const imageApi = settings.providers.find((item) => item.kind === "api" && item.id === settings.image_provider);
  const images = settings.image_provider === "" ? (ready ? t(`same as text (${text})`, `跟随文字（${text}）`) : none)
    : settings.image_provider === "off" ? t("not read", "不识别")
    : settings.image_provider === "ocr" ? (settings.ocr_status === "ready" ? t("Local OCR", "本地 OCR") : none)
    : imageApi && imageApi.key_source !== "none" ? imageApi.label : none;
  return (
    <p className="mt-3 rounded-lg bg-mist/60 px-3 py-2 text-[13px] text-steel" aria-label={t("In use now", "当前使用")}>
      <span className="eyebrow mr-2 text-[11px]">{t("In use", "当前")}</span>
      {t("Text and PDFs", "文字和 PDF")}: <strong className={ready ? "text-ink" : "text-berry"}>{text}</strong>
      <span className="mx-2 text-faint">·</span>
      {t("Images", "图片")}: <strong className={images === none ? "text-berry" : "text-ink"}>{images}</strong>
      {!ready ? <span className="mt-0.5 block text-[12.5px] text-faint">{t("Add an API key below, or install the local model in the Local tab.", "在下面添加一个 API 密钥，或在\"本地\"标签页安装本地模型。")}</span> : null}
    </p>
  );
}

/** A framed section with an icon and a title, so "text" and "images" read as separate parts. */
function EngineCard({ icon, title, subtitle, label, children }: { icon: ReactNode; title: string; subtitle: string; label: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-cloud/60 p-4" aria-label={label}>
      <header className="flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-mist text-ink">{icon}</span>
        <div className="min-w-0">
          <h3 className="display text-[17px] leading-6 text-ink">{title}</h3>
          <p className="text-[13px] text-steel">{subtitle}</p>
        </div>
      </header>
      <div className="mt-4">{children}</div>
    </section>
  );
}

const textCard = () => ({
  icon: <FileText className="h-5 w-5" aria-hidden />, label: t("Text and PDFs", "文字和 PDF"),
  title: t("Text and PDFs", "文字和 PDF"),
  subtitle: t("Reads the message and the text of PDF attachments, and decides what the tasks are.", "读取消息正文和 PDF 附件里的文字，并判断有哪些任务。"),
});
const imageCard = () => ({
  icon: <ImageIcon className="h-5 w-5" aria-hidden />, label: t("Images", "图片"),
  title: t("Images", "图片"),
  subtitle: t("Reads the text in image attachments; tasks found in an image are marked for review.", "读取图片附件里的文字；从图片里读出的任务会标记为待核对。"),
});

function ApiEngines({ settings, onSaved }: { settings: AiSettings; onSaved: () => void }) {
  const apis = settings.providers.filter((item) => item.kind === "api");
  const [selected, setSelected] = useState<AiProviderOption["id"]>(apis.some((item) => item.id === settings.provider) ? settings.provider as AiProviderOption["id"] : "deepseek");
  const option = apis.find((item) => item.id === selected) ?? apis[0];
  return (
    <div className="mt-4 grid gap-4">
      <EngineCard {...textCard()}>
        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label={t("API provider", "API 服务商")}>
          {apis.map((item) => (
            <button key={item.id} type="button" role="radio" aria-checked={selected === item.id} onClick={() => setSelected(item.id)}
              className={`rounded-lg border px-3 py-2.5 text-left transition ${selected === item.id ? "border-ink bg-paper shadow-soft" : "border-line hover:border-steel/40"}`}>
              <span className="block text-[14px] font-semibold text-ink">{item.label}{settings.provider === item.id && textReady(settings) ? <span className="pill ml-2 bg-sea/10 text-sea">{t("In use", "使用中")}</span> : null}</span>
              <span className="mt-0.5 block text-[12.5px] text-faint">{keyLabel(item)}</span>
            </button>
          ))}
        </div>
        {option ? <ApiForm key={option.id} option={option} inUse={settings.provider === option.id} onSaved={onSaved} /> : null}
      </EngineCard>
      <EngineCard {...imageCard()}>
        <ApiImages settings={settings} />
      </EngineCard>
    </div>
  );
}

const IMAGE_CHOICES: Array<{ id: AiImageChoice; en: string; zh: string }> = [
  { id: "", en: "Same as text", zh: "跟随文字引擎" },
  { id: "deepseek", en: "DeepSeek", zh: "DeepSeek" },
  { id: "openai", en: "OpenAI GPT", zh: "OpenAI GPT" },
  { id: "anthropic", en: "Claude", zh: "Claude" },
  { id: "off", en: "Don't read images", zh: "不识别图片" },
];

/** Which API reads images: the text engine, another API (it copies the text out for the text engine), or none. */
function ApiImages({ settings }: { settings: AiSettings }) {
  const [choice, setChoice] = useState<AiImageChoice>(settings.image_provider);
  const [key, setKey] = useState("");
  const save = useSave(() => setKey(""));
  const option = settings.providers.find((item) => item.kind === "api" && item.id === choice);
  const textEngine = settings.providers.find((item) => item.id === settings.provider);
  const askKey = option?.key_source === "none";
  const unchanged = choice === settings.image_provider && !key.trim();
  const ready = textReady(settings);
  const detail = (id: AiImageChoice) => {
    if (id === "") return ready ? textEngine?.label ?? settings.provider : t("No text engine yet", "暂无文字引擎");
    if (id === "off") return t("Only text and PDFs", "只读文字和 PDF");
    const item = settings.providers.find((provider) => provider.id === id);
    return item ? keyLabel(item) : "";
  };
  return (
    <form className="grid gap-3" onSubmit={(event) => { event.preventDefault(); save.mutate({ image_provider: choice, ...(key.trim() ? { api_key: key.trim() } : {}) }); }}>
      {settings.image_provider === "ocr" ? (
        <p className="text-[13px] text-steel">{t("Images are read by local OCR now (Local tab). Choose an option here to switch back.", "现在图片由本地 OCR 读取（在\"本地\"标签页设置）。在这里选一项即可切回。")}</p>
      ) : null}
      <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-5" role="radiogroup" aria-label={t("Image engine", "图片识别引擎")}>
        {IMAGE_CHOICES.map((item) => (
          <button key={item.id || "same"} type="button" role="radio" aria-checked={choice === item.id} onClick={() => { setChoice(item.id); setKey(""); }}
            className={`rounded-lg border px-3 py-2.5 text-left transition ${choice === item.id ? "border-ink bg-paper shadow-soft" : "border-line hover:border-steel/40"}`}>
            <span className="block text-[14px] font-semibold text-ink">{t(item.en, item.zh)}{settings.image_provider === item.id && imageInUse(settings, item.id, ready) ? <span className="pill ml-2 bg-sea/10 text-sea">{t("In use", "使用中")}</span> : null}</span>
            <span className="mt-0.5 block truncate text-[12.5px] text-faint">{detail(item.id)}</span>
          </button>
        ))}
      </div>
      {askKey && option ? (
        <label className="block sm:max-w-md">
          <span className="field-label">{t(`${option.label} API key for images`, `用于图片的 ${option.label} API 密钥`)}</span>
          <input className="field" type="password" autoComplete="off" value={key} onChange={(event) => setKey(event.target.value)} placeholder={t("Paste your key", "粘贴你的密钥")} />
        </label>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" className="primary-button" disabled={save.isPending || unchanged || (askKey && !key.trim())}>{t("Save image engine", "保存图片设置")}</button>
        {option ? <span className="text-[13px] text-steel">{t(`Images are sent to ${option.host} with model ${option.model}.`, `图片会发送到 ${option.host}，使用模型 ${option.model}。`)}</span> : null}
        {save.isSuccess && unchanged ? <span className="text-[13px] text-sea" role="status">{t("Saved.", "已保存。")}</span> : null}
      </div>
      {save.isError ? <p className="text-[13px] text-berry" role="alert">{save.error.message}</p> : null}
    </form>
  );
}

/** An image choice is really in use only when whatever reads the images can run. */
function imageInUse(settings: AiSettings, id: AiImageChoice, textIsReady: boolean) {
  if (id === "") return textIsReady;
  if (id === "off") return true;
  const option = settings.providers.find((item) => item.id === id);
  return Boolean(option && option.key_source !== "none");
}

const MODEL_STEPS: Step[] = [
  { key: "download", en: "Download", zh: "下载" },
  { key: "unpack", en: "Unpack", zh: "解压" },
  { key: "test", en: "Test", zh: "测试" },
];
const OCR_STEPS: Step[] = [
  { key: "resolve", en: "Prepare", zh: "准备" },
  { key: "download", en: "Download packages", zh: "下载组件" },
  { key: "install", en: "Install", zh: "安装组件" },
  { key: "models", en: "Download models", zh: "下载识别模型" },
  { key: "test", en: "Self-test", zh: "自检" },
];

/** The Local tab: exactly two optional add-ons, Qwen3.5 for text and local OCR for images. */
function LocalEngines({ settings }: { settings: AiSettings }) {
  const save = useSave();
  const both = settings.provider === "qwen35" && settings.image_provider === "ocr";
  return (
    <div className="mt-4 grid gap-4">
      <EngineCard {...textCard()} title={t("Text and PDFs: Qwen3.5", "文字和 PDF：Qwen3.5")}>
        <AddonPanel name="Qwen3.5" queryKey="ai-local-model" fetcher={fetchLocalModel} installer={installLocalModel} remover={removeLocalModel}
          steps={MODEL_STEPS} size={t("about 2.8 GB", "约 2.8 GB")}
          removeNote={t("Removing it switches text back to an API engine.", "卸载后，文字会自动切回 API 引擎。")}
          description={t("A local language model that reads messages on this computer. Slower than the APIs (about 30-60 seconds a message) and somewhat less accurate.",
            "在这台电脑上读消息的本地语言模型。比 API 慢（每条消息约 30–60 秒），准确度也稍低。")}
          inUse={settings.provider === "qwen35"} useLabel={t("Use for text", "用于文字")} onUse={() => save.mutate({ provider: "qwen35" })} saving={save.isPending} />
      </EngineCard>
      <EngineCard {...imageCard()} title={t("Images: local OCR", "图片：本地 OCR")}>
        <AddonPanel name={t("Local OCR", "本地 OCR")} queryKey="ai-local-ocr" fetcher={fetchLocalOcr} installer={installLocalOcr} remover={removeLocalOcr}
          steps={OCR_STEPS} size={t("about 0.5 GB to download, 2 GB installed", "下载约 0.5 GB，安装后约 2 GB")}
          removeNote={t("Removing it switches images back to the text engine.", "卸载后，图片会自动改为跟随文字引擎。")}
          description={t("Reads printed text in images on this computer, free. Handwriting and skewed photos read less well.",
            "在这台电脑上免费识别图片里的印刷文字；手写和拍歪的照片效果较差。")}
          inUse={settings.image_provider === "ocr"} useLabel={t("Use for images", "用于图片")} onUse={() => save.mutate({ image_provider: "ocr" })} saving={save.isPending} />
      </EngineCard>
      {save.isError ? <p className="text-[13px] text-berry" role="alert">{save.error.message}</p> : null}
      <p className={`text-[13px] ${both ? "text-sea" : "text-steel"}`}>{both
        ? t("Both text and images are read on this computer: nothing is sent out.", "文字和图片都在这台电脑上处理：内容完全不会发出去。")
        : t("Use both to keep everything on this computer. To go back to an API, choose one in the API tab.", "两个都启用后，所有内容都留在这台电脑上。要切回 API，在\"API\"标签页里选择即可。")}</p>
    </div>
  );
}

type AddonProps = {
  name: string; queryKey: string; steps: Step[]; size: string; description: string; removeNote: string;
  fetcher: () => Promise<AddonStatus>; installer: () => Promise<AddonStatus>; remover: () => Promise<AddonStatus>;
  inUse: boolean; useLabel: string; onUse: () => void; saving: boolean;
};

/** Install, follow, use and remove one local add-on. A failed install has already been cleaned up on the server. */
function AddonPanel({ name, queryKey, steps, size, description, removeNote, fetcher, installer, remover, inUse, useLabel, onUse, saving }: AddonProps) {
  const client = useQueryClient();
  const query = useQuery({ queryKey: [queryKey], queryFn: fetcher, refetchInterval: (state) => (isInstalling(state.state.data) ? 2000 : false) });
  const install = useMutation({ mutationFn: installer, onSuccess: (data) => client.setQueryData([queryKey], data) });
  const remove = useMutation({ mutationFn: remover, onSuccess: (data) => client.setQueryData([queryKey], data) });
  const status = query.data;
  const job = status?.install;
  const installed = status?.status === "ready";
  // Installing or removing changes what can be chosen and what the engine panel shows.
  useEffect(() => {
    void client.invalidateQueries({ queryKey: ["ai-settings"] });
    void client.invalidateQueries({ queryKey: ["ai-status"] });
  }, [installed, client]);
  if (query.isLoading) return <p className="text-[13px] text-steel">{t("Checking...", "正在检查…")}</p>;
  if (!status) return <p className="text-[13px] text-berry" role="alert">{t("This add-on's status is unavailable.", "无法获取该组件的状态。")}</p>;
  return (
    <div className="grid gap-3 text-[14px] leading-6 text-steel" aria-label={t(`${name} add-on`, `${name} 组件`)}>
      <p>{description}</p>
      {installed ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="mr-2 inline-flex items-center gap-1.5 text-ink"><CheckCircle2 className="h-4 w-4 text-sea" aria-hidden />
            {t(`Installed (${gigabytes(status.size_bytes)})`, `已安装（${gigabytes(status.size_bytes)}）`)}</span>
          {inUse ? <span className="pill bg-sea/10 text-sea">{t("In use", "使用中")}</span>
            : <button type="button" className="primary-button" disabled={saving} onClick={onUse}>{useLabel}</button>}
          <button type="button" className="secondary-button" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t(`Remove ${name}`, `卸载${name}`)}
          </button>
          {inUse ? <span className="text-[12.5px] text-faint">{removeNote}</span> : null}
        </div>
      ) : isInstalling(status) && job ? (
        <AddonProgress label={t(`${name} install progress`, `${name} 安装进度`)} steps={steps} stage={job.stage} percent={job.percent}
          detail={job.stage === "download" && job.total_bytes ? `${gigabytes(job.completed_bytes)} / ${gigabytes(job.total_bytes)}` : ""} />
      ) : (
        <div className="grid gap-2">
          {job?.status === "failed" ? <p className="text-[13px] text-berry" role="alert">{job.message}</p> : null}
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="primary-button" disabled={install.isPending} onClick={() => install.mutate()}>
              <Download className="h-4 w-4" aria-hidden />{job?.status === "failed" ? t("Install again", "重新安装") : t(`Install ${name}`, `安装${name}`)}
            </button>
            <span className="text-[13px] text-faint">{size}</span>
          </div>
        </div>
      )}
      {install.isError ? <p className="text-[13px] text-berry" role="alert">{install.error.message}</p> : null}
      {remove.isError ? <p className="text-[13px] text-berry" role="alert">{remove.error.message}</p> : null}
    </div>
  );
}

function isInstalling(status: AddonStatus | undefined) {
  return status?.install?.status === "queued" || status?.install?.status === "running";
}

type Step = { key: string; en: string; zh: string };

/** The steps of an install, the current one highlighted, and one bar for the whole job. */
function AddonProgress({ label, steps, stage, percent, detail }: { label: string; steps: Step[]; stage: string; percent: number; detail: string }) {
  const index = Math.max(0, steps.findIndex((step) => step.key === stage));
  const current = steps[index];
  return (
    <div role="status" aria-label={label}>
      <ol className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px]">
        {steps.map((step, position) => (
          <li key={step.key} className={`inline-flex items-center gap-1 ${position < index ? "text-sea" : position === index ? "font-semibold text-ink" : "text-faint"}`}>
            {position < index ? <CheckCircle2 className="h-3.5 w-3.5" aria-hidden /> : <span className="tabular-nums">{position + 1}.</span>}
            {t(step.en, step.zh)}
          </li>
        ))}
      </ol>
      <div className="mt-2 flex items-baseline justify-between gap-3">
        <span className="font-semibold text-ink">{t(current.en, current.zh)}</span>
        <span className="tabular-nums text-ink">{percent}%</span>
      </div>
      <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-mist" role="progressbar" aria-label={label} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full bg-sea transition-all" style={{ width: `${Math.max(percent, 2)}%` }} />
      </div>
      <p className="mt-1 text-[12.5px] text-faint">
        {detail ? `${detail} · ` : ""}{t("You can keep using TaskFlow meanwhile.", "期间可以继续使用 TaskFlow。")}
      </p>
    </div>
  );
}

function keyLabel(item: AiProviderOption) {
  if (item.key_source === "user") return t(`Your key ••••${item.key_hint}`, `你的密钥 ••••${item.key_hint}`);
  if (item.key_source === "server") return t("Server key", "服务器密钥");
  return t("No key yet", "尚未添加密钥");
}

function useSave(onSaved?: () => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (payload: AiSettingsUpdate) => updateAiSettings(payload),
    onSuccess: (data) => {
      client.setQueryData(["ai-settings"], data);
      void client.invalidateQueries({ queryKey: ["ai-status"] });
      onSaved?.();
    },
  });
}

function ApiForm({ option, inUse, onSaved }: { option: AiProviderOption; inUse: boolean; onSaved: () => void }) {
  const [model, setModel] = useState(option.model);
  const [key, setKey] = useState("");
  const save = useSave(onSaved);
  const remove = useSave();
  const verify = useMutation({ mutationFn: () => verifyAiKey(option.id) });
  const needsKey = option.key_source === "none" && !key.trim();
  const listId = `models-${option.id}`;
  return (
    <form className="mt-4 grid gap-4" onSubmit={(event) => { event.preventDefault(); save.mutate({ provider: option.id, model, ...(key.trim() ? { api_key: key.trim() } : {}) }); }}>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="field-label">{t("Model", "模型")}</span>
          <input className="field" list={listId} value={model} onChange={(event) => setModel(event.target.value)} placeholder={option.default_model} spellCheck={false} />
          <datalist id={listId}>{option.suggested_models.map((name) => <option key={name} value={name} />)}</datalist>
        </label>
        <label className="block">
          <span className="field-label">{t("API key", "API 密钥")}</span>
          <input className="field" type="password" autoComplete="off" value={key} onChange={(event) => setKey(event.target.value)}
            placeholder={option.key_source === "user" ? t(`Saved ••••${option.key_hint} — paste to replace`, `已保存 ••••${option.key_hint}，粘贴可替换`) : t("Paste your key", "粘贴你的密钥")} />
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" className="primary-button" disabled={save.isPending || needsKey}>
          <KeyRound className="h-4 w-4" aria-hidden />{inUse ? t("Save", "保存") : t(`Use ${option.label}`, `使用 ${option.label}`)}
        </button>
        <button type="button" className="secondary-button" disabled={verify.isPending || option.key_source === "none"} onClick={() => verify.mutate()}>
          {t("Check key", "检查密钥")}
        </button>
        {option.key_source === "user" ? (
          <button type="button" className="secondary-button" disabled={remove.isPending} onClick={() => remove.mutate({ provider: option.id, clear_key: true })}>
            {t("Remove my key", "删除我的密钥")}
          </button>
        ) : null}
        {option.key_url ? (
          <a className="inline-flex items-center gap-1 text-[13px] text-steel underline-offset-2 hover:text-ink hover:underline" href={option.key_url} target="_blank" rel="noreferrer">
            {t("Get a key", "获取密钥")}<ExternalLink className="h-3 w-3" aria-hidden />
          </a>
        ) : null}
      </div>
      {needsKey ? <p className="text-[13px] text-steel">{t(`Paste a ${option.label} API key to use this engine. Messages are sent to ${option.host}.`, `粘贴 ${option.label} 的 API 密钥后即可使用。消息会发送到 ${option.host}。`)}</p> : null}
      {save.isError ? <p className="text-[13px] text-berry" role="alert">{save.error.message}</p> : null}
      {verify.data ? <p className={`text-[13px] ${verify.data.ok ? "text-sea" : "text-berry"}`} role="status">{verify.data.message}</p> : null}
    </form>
  );
}

/** Shown where the local add-ons are off (the cloud deploy): why, and how to get them. */
function LocalUnavailable() {
  return (
    <div className="mt-4 grid gap-3 text-[14px] leading-6 text-steel">
      <p className="font-semibold text-ink">{t("Local engines are not available on this server. Use the API tab instead.", "此服务器不提供本地引擎，请使用\"API\"标签页。")}</p>
      <div className="rounded-lg border border-line bg-cloud p-3">
        <p className="font-semibold text-ink">{t("Why", "原因")}</p>
        <ul className="mt-1 list-disc pl-5">
          <li>{t("The local model and local OCR need several GB of memory while they run, more than this shared server can spare.", "本地模型和本地 OCR 运行时需要好几 GB 内存，这台共享服务器腾不出来。")}</li>
          <li>{t("\"Local\" means your own computer: your messages never leave it.", "\"本地\"指的是你自己的电脑，消息不会离开本机。")}</li>
        </ul>
      </div>
      <div className="rounded-lg border border-line bg-cloud p-3">
        <p className="font-semibold text-ink">{t("To use them, run TaskFlow on your computer", "想用本地引擎：把 TaskFlow 部署到你自己的电脑上")}</p>
        <ol className="mt-1 list-decimal pl-5">
          <li>{t("Install Docker Desktop and get the TaskFlow project folder.", "安装 Docker Desktop，并获取 TaskFlow 项目文件夹。")}</li>
          <li>{t("Double-click Start-TaskFlow.cmd in that folder; it opens TaskFlow when ready.", "双击该文件夹里的 Start-TaskFlow.cmd，准备好后会自动打开 TaskFlow。")}</li>
          <li>{t("Open Connections → Switch engine → Local, and install Qwen3.5 and local OCR with one click each.", "打开 连接 → 切换引擎 → 本地，一键安装 Qwen3.5 和本地 OCR。")}</li>
        </ol>
      </div>
    </div>
  );
}
