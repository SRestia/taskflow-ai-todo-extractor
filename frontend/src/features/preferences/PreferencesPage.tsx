import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clock3, Languages, LocateFixed, Moon, Plus, Star, Sun, Trash2 } from "lucide-react";
import { useState } from "react";

import { Bi } from "../../components/Bilingual";
import { ErrorState, LoadingState } from "../../components/StateViews";
import { TimeZonePicker } from "../../components/TimeZonePicker";
import { createImportantSender, createProtectedTimeRule, deleteImportantSender, deleteProtectedTimeRule, fetchImportantSenders, fetchProtectedTimeRules, updateProtectedTimeRule, updateTimePreference } from "../../lib/api";
import { t, useLanguage } from "../../lib/i18n";
import { useTheme } from "../../lib/theme";
import { deviceTimeZone } from "../../lib/timezone";
import { refreshWorkQueries } from "../../lib/workQueries";
import { useTimeZone } from "../../app/useTimeZone";
import type { ImportantSender, ProtectedTimeRule, ProtectedTimeRulePayload } from "../../types/api";

const days: Array<[string, string]> = [["Mon", "周一"], ["Tue", "周二"], ["Wed", "周三"], ["Thu", "周四"], ["Fri", "周五"], ["Sat", "周六"], ["Sun", "周日"]];

export function PreferencesPage() {
  const queryClient = useQueryClient();
  const timePreference = useTimeZone();
  const timeZone = timePreference.timeZone;
  const [zoneDraft, setZoneDraft] = useState<string | null>(null);
  const selectedZone = zoneDraft ?? timeZone;
  const [confirmZone, setConfirmZone] = useState(false);
  const [enableAutoAfterConfirm, setEnableAutoAfterConfirm] = useState(false);
  const zoneMutation = useMutation({
    mutationFn: updateTimePreference,
    onSuccess: async () => {
      setConfirmZone(false);
      setEnableAutoAfterConfirm(false);
      setZoneDraft(null);
      await queryClient.invalidateQueries();
    },
  });
  const query = useQuery({ queryKey: ["protected-time-rules"], queryFn: fetchProtectedTimeRules });
  const refresh = () => Promise.all([
    queryClient.invalidateQueries({ queryKey: ["protected-time-rules"] }),
    refreshWorkQueries(queryClient),
  ]);
  const createMutation = useMutation({
    mutationFn: (weekday: number) =>
      createProtectedTimeRule({ weekday, start_time: "12:00", end_time: "13:00", all_day: false, label: t("Rest", "休息"), timezone: timeZone, enabled: true }),
    onSuccess: refresh,
  });
  const createAllDayMutation = useMutation({
    mutationFn: (weekday: number) =>
      createProtectedTimeRule({ weekday, start_time: null, end_time: null, all_day: true, label: t("Protected day", "休息日"), timezone: timeZone, enabled: true }),
    onSuccess: refresh,
  });
  const updateMutation = useMutation({ mutationFn: ({ id, payload }: { id: number; payload: Partial<ProtectedTimeRulePayload> }) => updateProtectedTimeRule(id, payload), onSuccess: refresh });
  const deleteMutation = useMutation({ mutationFn: deleteProtectedTimeRule, onSuccess: refresh });
  const autoTimezone = timePreference.data?.auto_timezone ?? false;
  const deviceZone = deviceTimeZone();

  const toggleAutoTimezone = () => {
    if (autoTimezone) {
      zoneMutation.mutate({ timezone: timeZone, auto_timezone: false });
      return;
    }
    if (deviceZone === timeZone) {
      zoneMutation.mutate({ timezone: timeZone, auto_timezone: true });
      return;
    }
    setZoneDraft(deviceZone);
    setEnableAutoAfterConfirm(true);
    setConfirmZone(true);
  };

  if (query.isLoading) return <LoadingState label={t("Loading preferences", "正在加载偏好设置")} />;
  if (query.isError) return <ErrorState message={query.error.message} onRetry={() => void query.refetch()} />;
  const rules = query.data ?? [];

  return (
    <section className="space-y-5">
      {[createMutation, createAllDayMutation, updateMutation, deleteMutation].filter((operation) => operation.isError).map((operation, index) =>
        <ErrorState key={index} message={operation.error?.message ?? t("Could not save the rest rule.", "无法保存休息规则。")} />)}
      <div className="grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <div className="grid gap-5">
        <LanguageSetting />
        <AppearanceSetting />
      </div>
      <div className="surface rounded-xl px-5 py-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="eyebrow min-w-[220px] flex-1">
            <Bi en="Planning time zone" zh="规划时区" />
            <TimeZonePicker className="mt-2" value={selectedZone} onChange={(zone) => { setZoneDraft(zone); setEnableAutoAfterConfirm(false); setConfirmZone(false); }} label={t("Planning time zone", "规划时区")} disabled={autoTimezone} />
          </div>
          <button className="secondary-button" type="button" disabled={autoTimezone || selectedZone === timeZone || zoneMutation.isPending} onClick={() => { setEnableAutoAfterConfirm(false); setConfirmZone(true); }}>{t("Change time zone", "更改时区")}</button>
        </div>
        <div className="mt-4 flex items-center justify-between gap-4 border-t border-line pt-4">
          <div className="flex min-w-0 items-start gap-3">
            <LocateFixed className="mt-0.5 h-5 w-5 shrink-0 text-sea" aria-hidden />
            <div>
              <p className="text-sm font-semibold text-ink">{t("Automatically follow device time zone", "自动跟随设备时区")}</p>
              <p className="mt-1 text-sm text-steel">{t(`Detected: ${deviceZone}. Off by default; when off, your selected time zone stays fixed while travelling.`, `检测到：${deviceZone}。默认关闭；关闭时，出行期间仍保持你选择的时区。`)}</p>
            </div>
          </div>
          <button
            type="button"
            className={["relative h-6 w-11 shrink-0 rounded-full transition disabled:cursor-not-allowed disabled:opacity-60", autoTimezone ? "bg-sea" : "bg-line"].join(" ")}
            onClick={toggleAutoTimezone}
            disabled={zoneMutation.isPending}
            aria-label={autoTimezone ? t("Disable automatic device time zone", "关闭自动跟随设备时区") : t("Enable automatic device time zone", "开启自动跟随设备时区")}
            aria-pressed={autoTimezone}
          >
            <span className={["absolute top-1 h-4 w-4 rounded-full bg-white transition", autoTimezone ? "left-6" : "left-1"].join(" ")} />
          </button>
        </div>
        {confirmZone ? (
          <div className="mt-4 rounded-lg border border-saffron/40 bg-saffron/10 p-3 text-sm">
            <p>{enableAutoAfterConfirm ? t(`Automatic mode will switch to the detected device time zone, ${selectedZone}. `, `自动模式将切换到检测到的设备时区 ${selectedZone}。`) : ""}{t(`Existing timed tasks will keep their real time but appear at ${selectedZone} local time. Your old rest rules will be archived; set new ones below.`, `已有的定时任务保持实际时间不变，但会按 ${selectedZone} 当地时间显示。旧的休息规则将被归档，请在下方重新设置。`)}</p>
            <div className="mt-3 flex gap-2">
              <button className="primary-button" type="button" disabled={zoneMutation.isPending} onClick={() => zoneMutation.mutate({ timezone: selectedZone, auto_timezone: enableAutoAfterConfirm })}>{t("Confirm change", "确认更改")}</button>
              <button className="secondary-button" type="button" onClick={() => { setConfirmZone(false); setEnableAutoAfterConfirm(false); setZoneDraft(null); }}>{t("Cancel", "取消")}</button>
            </div>
          </div>
        ) : null}
        {zoneMutation.isError ? <p className="mt-2 text-sm text-berry">{t("Could not change the time zone.", "无法更改时区。")}</p> : null}
      </div>
      </div>
      <div className="surface overflow-hidden rounded-xl">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line/70 px-5 py-4">
          <div className="flex items-center gap-2">
            <Clock3 className="h-5 w-5 text-sea" aria-hidden />
            <div>
              <p className="kicker"><Bi en="Protected time" zh="休息时间" /></p>
              <h2 className="display mt-1 text-[22px] leading-7">{t("Weekly rest schedule", "每周休息时间")}</h2>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <p className="hidden text-[13px] text-faint md:block">{t("Tasks scheduled inside protected time are flagged for review.", "安排在休息时间内的任务会被标记为待确认。")}</p>
            <span className="pill bg-sea/10 text-sea">{timeZone}</span>
          </div>
        </div>

        <div className="grid gap-px bg-line/60 sm:grid-cols-2 lg:grid-cols-4 min-[1700px]:grid-cols-7">

        {days.map(([dayEn, dayZh], weekday) => {
          const day = t(dayEn, dayZh);
          const allDayRule = rules.find((rule) => rule.weekday === weekday && rule.all_day);
          const dayRules = rules.filter((rule) => rule.weekday === weekday && !rule.all_day);
          const allDayEnabled = allDayRule?.enabled ?? false;
          return (
            <div className="flex min-h-[220px] min-w-0 flex-col bg-cloud p-4" key={dayEn}>
              <div className="flex items-center justify-between gap-2">
                <h3 className="display text-[18px] leading-6 text-ink">{day}</h3>
                <div className="flex items-center gap-2">
                  <span className="eyebrow text-[11px]"><Bi en="All day" zh="全天" /></span>
                  <button
                    type="button"
                    className={["relative h-6 w-11 shrink-0 rounded-full transition disabled:cursor-not-allowed disabled:opacity-60", allDayEnabled ? "bg-sea" : "bg-line"].join(" ")}
                    onClick={() => {
                      if (allDayRule) {
                        updateMutation.mutate({ id: allDayRule.id, payload: { enabled: !allDayRule.enabled } });
                      } else {
                        createAllDayMutation.mutate(weekday);
                      }
                    }}
                    disabled={updateMutation.isPending || createAllDayMutation.isPending}
                    aria-label={allDayEnabled ? t(`Disable all-day protection for ${dayEn}`, `关闭${dayZh}全天休息`) : t(`Enable all-day protection for ${dayEn}`, `开启${dayZh}全天休息`)}
                    aria-pressed={allDayEnabled}
                  >
                    <span className={["absolute top-1 h-4 w-4 rounded-full bg-white transition", allDayEnabled ? "left-6" : "left-1"].join(" ")} />
                  </button>
                </div>
              </div>
              {allDayEnabled ? <p className="mt-3 rounded-lg bg-sea/10 px-3 py-2 text-[13px] text-sea">{t("The whole day is protected.", "全天休息。")}</p> : null}
              <div className="mt-3 flex-1 space-y-2">
                {dayRules.length === 0 && !allDayEnabled ? (
                  <p className="py-2 text-[13px] text-faint">{t("No protected time", "没有休息时间")}</p>
                ) : null}
                {dayRules.map((rule) => (
                  <RuleEditor
                    key={rule.id}
                    rule={rule}
                    busy={updateMutation.isPending || deleteMutation.isPending}
                    onUpdate={(payload) => updateMutation.mutate({ id: rule.id, payload })}
                    onDelete={() => deleteMutation.mutate(rule.id)}
                  />
                ))}
              </div>
              <button className="mt-3 inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-dashed border-line text-[13px] font-semibold text-steel transition hover:border-ink/30 hover:text-ink disabled:opacity-50" type="button" onClick={() => createMutation.mutate(weekday)} disabled={createMutation.isPending}>
                <Plus className="h-3.5 w-3.5" aria-hidden />
                {t("Add", "添加")}
              </button>
            </div>
          );
        })}
        </div>
      </div>
      <ImportantSendersCard />
    </section>
  );
}

function ImportantSendersCard() {
  const queryClient = useQueryClient();
  const [pattern, setPattern] = useState("");
  const [label, setLabel] = useState("");
  const query = useQuery({ queryKey: ["important-senders"], queryFn: fetchImportantSenders });
  const refresh = () => Promise.all([
    queryClient.invalidateQueries({ queryKey: ["important-senders"] }),
    refreshWorkQueries(queryClient),
  ]);
  const createMutation = useMutation({
    mutationFn: createImportantSender,
    onSuccess: () => { setPattern(""); setLabel(""); void refresh(); },
  });
  const deleteMutation = useMutation({ mutationFn: deleteImportantSender, onSuccess: refresh });
  const senders = query.data ?? [];
  const canAdd = pattern.trim().length > 0 && pattern.trim().length <= 120 && label.trim().length <= 40 && !createMutation.isPending;

  return (
    <div className="surface overflow-hidden rounded-xl">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line/70 px-5 py-4">
        <div className="flex items-center gap-2">
          <Star className="h-5 w-5 text-sea" aria-hidden />
          <div>
            <p className="kicker"><Bi en="Important senders" zh="重要发件人" /></p>
            <h2 className="display mt-1 text-[22px] leading-7">{t("Senders whose tasks you always want to see", "你始终想看到其任务的人")}</h2>
          </div>
        </div>
        <p className="hidden text-[13px] text-faint md:block">{t("A pattern matches part of a sender name or email, ignoring case.", "规则会不分大小写地匹配发件人姓名或邮箱的一部分。")}</p>
      </div>
      <div className="px-5 py-4">
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (!canAdd) return;
            createMutation.mutate({ pattern: pattern.trim(), label: label.trim() || undefined });
          }}
        >
          <label className="block min-w-[200px] flex-1">
            <span className="field-label">{t("Pattern", "匹配规则")}</span>
            <input className="field" value={pattern} maxLength={120} onChange={(event) => setPattern(event.target.value)} placeholder={t('e.g. "lisa", "@contoso.com", "老板"', '例如 "lisa"、"@contoso.com"、"老板"')} />
          </label>
          <label className="block min-w-[120px]">
            <span className="field-label">{t("Label (optional)", "标签（可选）")}</span>
            <input className="field" value={label} maxLength={40} onChange={(event) => setLabel(event.target.value)} placeholder={t("Boss", "老板")} />
          </label>
          <button className="primary-button" type="submit" disabled={!canAdd}>
            <Plus className="h-4 w-4" aria-hidden /> {t("Add", "添加")}
          </button>
        </form>
        {createMutation.isError ? <p className="mt-2 text-sm text-berry">{createMutation.error.message}</p> : null}
        {deleteMutation.isError ? <p className="mt-2 text-sm text-berry">{deleteMutation.error.message}</p> : null}
        {senders.length === 0 ? (
          <p className="mt-4 text-sm text-steel">{t("No important senders yet.", "还没有重要发件人。")}</p>
        ) : (
          <ul className="mt-4 space-y-2">
            {senders.map((sender: ImportantSender) => (
              <li key={sender.id} className="flex items-center justify-between gap-3 rounded-lg border border-line/70 bg-paper/40 px-3 py-2">
                <div className="min-w-0">
                  <span className="font-semibold text-ink">{sender.label || sender.pattern}</span>
                  {sender.label ? <span className="ml-2 text-sm text-steel">{sender.pattern}</span> : null}
                </div>
                <button className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-faint transition hover:bg-berry/10 hover:text-berry disabled:opacity-50" type="button" disabled={deleteMutation.isPending} onClick={() => deleteMutation.mutate(sender.id)} aria-label={t("Delete important sender", "删除重要发件人")}>
                  <Trash2 className="h-4 w-4" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function LanguageSetting() {
  const [language, setLanguage] = useLanguage();
  return (
    <div className="surface flex flex-wrap items-center justify-between gap-4 rounded-xl px-5 py-4">
      <div>
        <p className="eyebrow"><Bi en="Language" zh="语言" /></p>
        <p className="mt-1.5 text-sm text-steel">{t("Interface language. Saved on this device.", "界面语言，保存在此设备上。")}</p>
      </div>
      <div className="segmented w-56 grid-cols-2" role="radiogroup" aria-label={t("Interface language", "界面语言")}>
        {([["en", "English"], ["zh", "中文"]] as const).map(([value, label]) => (
          <button key={value} type="button" role="radio" aria-checked={language === value} lang={value === "zh" ? "zh-CN" : "en"}
            className={["segment inline-flex items-center justify-center gap-1.5", language === value ? "segment-active" : ""].join(" ")}
            onClick={() => setLanguage(value)}>
            {value === "en" ? <Languages className="h-3.5 w-3.5" aria-hidden /> : null}
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}

function AppearanceSetting() {
  const [theme, setTheme] = useTheme();
  return (
    <div className="surface flex flex-wrap items-center justify-between gap-4 rounded-xl px-5 py-4">
      <div>
        <p className="eyebrow"><Bi en="Appearance" zh="外观" /></p>
        <p className="mt-1.5 text-sm text-steel">{t("Day is warm paper; night is a calm slate for late hours. Saved on this device.", "白天是温暖的纸色，夜间是适合深夜的沉静石板色。保存在此设备上。")}</p>
      </div>
      <div className="segmented w-56 grid-cols-2" role="radiogroup" aria-label={t("Colour theme", "颜色主题")}>
        {(["day", "night"] as const).map((value) => (
          <button key={value} type="button" role="radio" aria-checked={theme === value}
            className={["segment inline-flex items-center justify-center gap-1.5", theme === value ? "segment-active" : ""].join(" ")}
            onClick={() => setTheme(value)}>
            {value === "day" ? <Sun className="h-3.5 w-3.5" aria-hidden /> : <Moon className="h-3.5 w-3.5" aria-hidden />}
            {value === "day" ? t("Day", "白天") : t("Night", "夜间")}
          </button>
        ))}
      </div>
    </div>
  );
}

function RuleEditor({ rule, busy, onUpdate, onDelete }: { rule: ProtectedTimeRule; busy: boolean; onUpdate: (payload: Partial<ProtectedTimeRulePayload>) => void; onDelete: () => void }) {
  const [draft, setDraft] = useState(rule);
  const [synced, setSynced] = useState(rule);
  if (synced !== rule) {
    setSynced(rule);
    setDraft(rule);
  }
  const set = <K extends keyof ProtectedTimeRule>(key: K, value: ProtectedTimeRule[K]) => setDraft((current) => ({ ...current, [key]: value }));

  const updateEnabled = () => {
    const enabled = !draft.enabled;
    set("enabled", enabled);
    onUpdate({ enabled });
  };

  const saveDraft = () => {
    if (!draft.label.trim() || !draft.start_time || !draft.end_time) return;
    if (JSON.stringify(toPayload(draft)) === JSON.stringify(toPayload(rule))) return;
    onUpdate(toPayload(draft));
  };

  return (
    <div className={["rounded-lg border p-2.5 transition", draft.enabled ? "border-line/70 bg-paper/40" : "border-dashed border-line text-faint"].join(" ")}>
      <div className="flex items-center gap-2">
        <input className="field h-8 min-w-0 flex-1 px-2 py-1 text-[14px] font-semibold" value={draft.label} onChange={(event) => set("label", event.target.value)} onBlur={saveDraft} aria-label={t("Protected time label", "休息时间名称")} />
        <button
          type="button"
          className={["relative h-5 w-9 shrink-0 rounded-full transition disabled:cursor-not-allowed disabled:opacity-60", draft.enabled ? "bg-sea" : "bg-line"].join(" ")}
          onClick={updateEnabled}
          disabled={busy}
          aria-label={draft.enabled ? t("Disable protected time", "关闭休息时间") : t("Enable protected time", "开启休息时间")}
          aria-pressed={draft.enabled}
        >
          <span className={["absolute top-0.5 h-4 w-4 rounded-full bg-white transition", draft.enabled ? "left-[18px]" : "left-0.5"].join(" ")} />
        </button>
        <button className="grid h-7 w-6 shrink-0 place-items-center rounded-md text-faint transition hover:bg-berry/10 hover:text-berry disabled:opacity-50" type="button" onClick={onDelete} disabled={busy} aria-label={t("Delete protected time", "删除休息时间")}>
          <Trash2 className="h-3.5 w-3.5" aria-hidden />
        </button>
      </div>
      <div className="mt-2 flex items-center gap-1.5">
        <input className="field time-compact h-8 min-w-0 flex-1 px-2 py-1 text-center text-[13px]" type="time" value={trimTime(draft.start_time)} onChange={(event) => set("start_time", event.target.value)} onBlur={saveDraft} aria-label={t("Start time", "开始时间")} />
        <span className="text-faint" aria-hidden>–</span>
        <input className="field time-compact h-8 min-w-0 flex-1 px-2 py-1 text-center text-[13px]" type="time" value={trimTime(draft.end_time)} onChange={(event) => set("end_time", event.target.value)} onBlur={saveDraft} aria-label={t("End time", "结束时间")} />
      </div>
    </div>
  );
}

function trimTime(value: string | null) {
  return value?.slice(0, 5) ?? "";
}

function toPayload(rule: ProtectedTimeRule): ProtectedTimeRulePayload {
  return {
    weekday: rule.weekday,
    start_time: rule.all_day ? null : trimTime(rule.start_time),
    end_time: rule.all_day ? null : trimTime(rule.end_time),
    all_day: rule.all_day,
    label: rule.label.trim(),
    timezone: rule.timezone,
    enabled: rule.enabled,
  };
}
