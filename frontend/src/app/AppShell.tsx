import { AlertTriangle, BookOpen, CalendarDays, CheckSquare, Globe2, Link2, LogOut, Settings2, Star, Trash2, UploadCloud, X } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

import { Bi } from "../components/Bilingual";
import { BrandMark } from "../components/BrandMark";
import { SidebarClock } from "../components/SidebarClock";
import { ThemeToggle } from "../components/ThemeToggle";
import { TimeZonePicker } from "../components/TimeZonePicker";
import { acknowledgeRestScheduleReminder, updateTimePreference } from "../lib/api";
import { dateLocale, t, useLanguage } from "../lib/i18n";
import { deviceTimeZone } from "../lib/timezone";
import { useTimeZone } from "./useTimeZone";
import { useSession } from "./session";
import { useImportActivity } from "./useImportActivity";

const navItems = [
  { to: "/calendar", label: "Calendar", zh: "日历", icon: CalendarDays },
  { to: "/tasks", label: "Tasks", zh: "任务", icon: CheckSquare },
  { to: "/important", label: "Important", zh: "重要事项", icon: Star },
  { to: "/bin", label: "Bin", zh: "回收站", icon: Trash2 },
  { to: "/import", label: "Import", zh: "导入", icon: UploadCloud },
  { to: "/connections", label: "Connections", zh: "连接", icon: Link2 },
  { to: "/preferences", label: "Preferences", zh: "偏好", icon: Settings2 },
  { to: "/manual", label: "Manual", zh: "说明书", icon: BookOpen },
];

const navGroups = [
  { label: "Daily work", zh: "日常工作", items: navItems.slice(0, 3) },
  { label: "Sources", zh: "数据来源", items: navItems.slice(4, 6) },
  { label: "Manage & help", zh: "管理与帮助", items: [navItems[3], ...navItems.slice(6)] },
];

const kickers: Record<string, [string, string]> = {
  "/manual": ["Help & documentation", "帮助与文档"],
  "/important": ["Starred by you", "由你标记"],
  "/bin": ["Deleted by you", "由你删除"],
  "/tasks": ["Task board", "任务看板"],
  "/calendar": ["Schedule", "日程"],
  "/import": ["Manual import", "手动导入"],
  "/connections": ["Sources", "数据源"],
  "/preferences": ["Settings", "设置"],
};

const titles: Record<string, [string, string]> = {
  "/manual": ["User manual", "用户说明书"],
  "/important": ["Important", "重要事项"],
  "/bin": ["Bin", "回收站"],
  "/tasks": ["Tasks", "任务"],
  "/calendar": ["Calendar", "日历"],
  "/import": ["Import", "导入"],
  "/connections": ["Connections", "连接"],
  "/preferences": ["Preferences", "偏好设置"],
};

const subtitles: Record<string, [string, string]> = {
  "/manual": ["Set up TaskFlow, connect your accounts and get your first tasks.", "部署 TaskFlow、连接账号并开始提取任务。"],
  "/important": ["Your starred tasks, across every date.", "你手动标星的任务，跨日期集中查看。"],
  "/bin": ["Tasks you deleted. Restore any of them.", "你删除的任务，可以随时恢复。"],
  "/tasks": ["Everything your inbox, chat and meetings asked of you.", "邮件、聊天和会议里交给你的每一件事。"],
  "/calendar": ["Your schedule and deadlines, day by day.", "按天查看你的日程和截止时间。"],
  "/import": ["Paste or upload a message and turn it into tasks.", "粘贴或上传一条消息，把它变成任务。"],
  "/connections": ["Accounts TaskFlow reads from. Read-only, always.", "TaskFlow 读取的账号，始终只读。"],
  "/preferences": ["Time zone, working week and protected rest time.", "时区、工作周和休息时间。"],
};

function todayLabel(timeZone: string) {
  try {
    return new Intl.DateTimeFormat(dateLocale(), { weekday: "long", day: "numeric", month: "long", timeZone }).format(new Date());
  } catch {
    return "";
  }
}

export function AppShell() {
  useImportActivity();
  const [language] = useLanguage();
  const session = useSession();
  const location = useLocation();
  const queryClient = useQueryClient();
  const preference = useTimeZone();
  const [suggestedZone, setSuggestedZone] = useState(deviceTimeZone);
  const setZone = useMutation({
    mutationFn: updateTimePreference,
    onSuccess: async () => {
      await queryClient.invalidateQueries();
    },
  });
  const dismissRestReminder = useMutation({
    mutationFn: acknowledgeRestScheduleReminder,
    onSuccess: (data) => queryClient.setQueryData(["time-preference"], data),
  });
  const mutateZone = setZone.mutate;
  const attemptedZone = useRef("");
  useEffect(() => {
    const detectedZone = deviceTimeZone();
    const key = `${preference.data?.timezone}->${detectedZone}`;
    if (!preference.data?.auto_timezone || preference.data.timezone === detectedZone || attemptedZone.current === key) return;
    attemptedZone.current = key;
    mutateZone({ timezone: detectedZone, auto_timezone: true });
  }, [preference.data?.auto_timezone, preference.data?.timezone, mutateZone]);
  return (
    <div className="min-h-[var(--screen)] bg-paper text-ink">
      <div className="flex min-h-[var(--screen)] flex-col lg:flex-row">
        <aside className="border-b border-line bg-paper px-4 py-3 lg:sticky lg:top-0 lg:flex lg:h-[var(--screen)] lg:w-[280px] lg:flex-col lg:border-b-0 lg:border-r lg:px-6 lg:py-6">
          <div className="mb-4 flex items-center gap-3.5 lg:mb-6 lg:px-1">
            <BrandMark />
            <div>
              <p className="display text-[19px] leading-5">TaskFlow</p>
              <p className="eyebrow mt-1 text-[11px]"><Bi en="Task inbox" zh="任务收件箱" /></p>
            </div>
          </div>
          <SidebarClock timeZone={preference.timeZone} />
          <nav className="flex gap-5 overflow-x-auto pb-2 lg:min-h-0 lg:flex-col lg:gap-7 lg:overflow-y-auto lg:pb-6" aria-label={t("Primary navigation", "主导航")}>
            {navGroups.map((group) => <div key={group.label} className="shrink-0" role="group" aria-label={t(group.label, group.zh)}>
              <p className="eyebrow mb-2 px-3 text-[10.5px] lg:mb-3 lg:px-4">{t(group.label, group.zh)}</p>
              <div className="flex gap-1 lg:flex-col lg:gap-1">
            {group.items.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    [
                      "flex min-h-10 shrink-0 items-center gap-3 rounded-r-lg px-3 py-2 text-[14px] transition lg:min-h-10 lg:border-l-2 lg:px-4",
                      isActive ? "font-semibold text-ink shadow-[inset_0_-2px_0_currentColor] lg:border-ink lg:bg-cloud/80 lg:shadow-none" : "text-steel hover:bg-mist/60 hover:text-ink lg:border-transparent",
                    ].join(" ")
                  }
                >
                  <Icon className="h-[18px] w-[18px] shrink-0" aria-hidden />
                  <span>{language === "zh" ? item.zh : item.label}</span>
                  {language === "zh" ? <span className="ml-auto hidden pl-3 text-[12px] font-normal text-faint lg:inline" aria-hidden="true">{item.label}</span> : null}
                </NavLink>
              );
            })}
              </div>
            </div>)}
          </nav>
          <div className="mt-auto hidden border-t border-line px-4 pt-5 lg:block">
            <p className="eyebrow text-[11px]"><Bi en="Planning zone" zh="规划时区" /></p>
            <p className="value mt-1.5 text-[14px]">{preference.timeZone}</p>
            <p className="eyebrow mt-5 text-[10.5px] tracking-[0.12em]">{t("Typeface MiSans © Xiaomi", "字体 MiSans © 小米")}</p>
          </div>
        </aside>
        <main className="min-w-0 flex-1">
          <header className="px-4 pt-5 md:px-10 md:pt-6">
            <div className="flex min-h-10 flex-wrap items-center justify-between gap-x-4 gap-y-2">
              <p className="kicker">{kickers[location.pathname] ? <Bi en={kickers[location.pathname][0]} zh={kickers[location.pathname][1]} /> : "TaskFlow"}</p>
              <div className="flex min-w-0 items-center gap-1">
                <span className="eyebrow hidden text-[11px] sm:inline">{todayLabel(preference.timeZone)}</span>
                <span className="inline-flex items-center gap-1.5 text-[11.5px] uppercase tracking-[0.08em] text-faint lg:hidden" title={t("Calendar and task display time zone", "日历和任务的显示时区")}>
                  <Globe2 className="h-3.5 w-3.5" aria-hidden />{preference.timeZone}
                </span>
                <span className="mx-3 hidden h-4 w-px bg-line sm:block" aria-hidden />
                <span className="flex min-w-0 items-center gap-2 pr-1" title={t(`Signed in as ${session.user.username}`, `当前登录：${session.user.username}`)}>
                  <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-mist text-[12.5px] font-semibold uppercase text-ink" aria-hidden>{session.user.username.slice(0, 1)}</span>
                  <span className="max-w-40 truncate text-[14px] font-semibold">{session.user.username}</span>
                </span>
                <ThemeToggle />
                <button className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-faint transition hover:bg-mist hover:text-ink" type="button" aria-label={t("Sign out", "退出登录")} title={t("Sign out", "退出登录")} onClick={() => void session.logout()}>
                  <LogOut className="h-4 w-4" aria-hidden />
                </button>
              </div>
            </div>
            <div className="mt-3 min-w-0">
              <h1 className="title-xl">{titles[location.pathname] ? t(...titles[location.pathname]) : "TaskFlow"}</h1>
              <p className="mt-2 text-[15.5px] text-steel">{subtitles[location.pathname] ? t(...subtitles[location.pathname]) : ""}</p>
            </div>
            <div className="rule mt-6" aria-hidden />
          </header>
          <div className="px-4 py-6 md:px-10">
            {/* Remount pages when the time zone or language changes so every label is rebuilt. */}
            <div key={`${preference.timeZone}|${language}`}><Outlet /></div>
          </div>
        </main>
      </div>
      {preference.isSuccess && !preference.data.configured ? (
        <div className="modal-backdrop">
          <div className="modal-panel" role="dialog" aria-modal="true" aria-label={t("Choose your time zone", "选择你的时区")}>
            <p className="kicker"><Bi en="Welcome" zh="欢迎" /></p><h2 className="display mt-2 text-[26px] leading-8">{t("Choose your time zone", "选择你的时区")}</h2><div className="rule mt-4" aria-hidden />
            <p className="mt-2 text-sm text-steel">{t(`Your device suggests ${deviceTimeZone()}. Dates without a stated time zone will use this setting.`, `你的设备建议使用 ${deviceTimeZone()}。没有注明时区的日期将使用此设置。`)}</p>
            <TimeZonePicker className="mt-4" value={suggestedZone} onChange={setSuggestedZone} label={t("Planning time zone", "规划时区")} />
            {setZone.isError ? <p className="mt-2 text-sm text-berry">{t("Could not save the time zone. Please try again.", "无法保存时区，请重试。")}</p> : null}
            <button className="primary-button mt-4 w-full justify-center" type="button" disabled={setZone.isPending} onClick={() => setZone.mutate({ timezone: suggestedZone, auto_timezone: false })}>{t("Use this time zone", "使用此时区")}</button>
          </div>
        </div>
      ) : null}
      {preference.data?.rest_schedule_review_required ? (
        <div className="fixed right-4 top-4 z-[60] w-[min(390px,calc(100vw-2rem))] rounded-lg border border-saffron/40 bg-saffron/10 p-4 shadow-panel" role="alert" aria-live="assertive">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-saffron" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-ink">{t("Time zone changed", "时区已更改")}</p>
              <p className="mt-1 text-sm leading-5 text-ink">{t("Please review your rest schedule. Previous rules have been paused.", "请检查你的休息时间安排，之前的规则已暂停。")}</p>
              <Link
                className="mt-3 inline-flex text-sm font-semibold text-ink underline decoration-saffron/50 underline-offset-4"
                to="/preferences"
                onClick={() => dismissRestReminder.mutate()}
              >
                {t("Review rest schedule", "检查休息时间")}
              </Link>
              {dismissRestReminder.isError ? <p className="mt-2 text-sm text-berry">{t("Could not dismiss the reminder. Please retry.", "无法关闭提醒，请重试。")}</p> : null}
            </div>
            <button
              type="button"
              className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-saffron transition hover:bg-saffron/15"
              title={t("Dismiss reminder", "关闭提醒")}
              aria-label={t("Dismiss time zone reminder", "关闭时区提醒")}
              disabled={dismissRestReminder.isPending}
              onClick={() => dismissRestReminder.mutate()}
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
