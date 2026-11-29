import { useEffect, useMemo, useState } from "react";

import { dateLocale, t, useLanguage } from "../lib/i18n";
import { Bi } from "./Bilingual";

export function SidebarClock({ timeZone }: { timeZone: string }) {
  const [language] = useLanguage();
  const [now, setNow] = useState(Date.now);
  const locale = dateLocale();
  const formatters = useMemo(() => ({
    time: new Intl.DateTimeFormat(locale, {
      timeZone, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    }),
    date: new Intl.DateTimeFormat(locale, {
      timeZone, year: "numeric", month: "short", day: "numeric",
    }),
    weekday: new Intl.DateTimeFormat(locale, { timeZone, weekday: "short" }),
  }), [locale, timeZone]);

  useEffect(() => {
    let timer: number;
    function schedule() {
      window.clearTimeout(timer);
      timer = window.setTimeout(update, 1000 - Date.now() % 1000);
    }
    function update() {
      setNow(Date.now());
      schedule();
    }
    function onVisible() {
      if (document.visibilityState === "visible") update();
    }
    schedule();
    window.addEventListener("focus", update);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", update);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  const label = formatters.time.format(now);
  const date = formatters.date.format(now);
  const weekday = formatters.weekday.format(now);
  const dateLabel = language === "zh" ? `${date} ${weekday}` : `${weekday}, ${date}`;

  return (
    // Same voice as the rest of the sidebar: a tracked label, then a light figure and a quiet date.
    <section className="mb-8 hidden px-4 lg:block" aria-label={t("Clock", "时钟")} title={timeZone}>
      <p className="eyebrow"><Bi en="Current time" zh="当前时间" /></p>
      <time className="figure mt-2.5 block whitespace-nowrap text-[30px] text-ink tabular-nums" dateTime={new Date(now).toISOString()} aria-label={t(`Current time in ${timeZone}: ${label}`, `${timeZone} 当前时间：${label}`)}>
        {label}
      </time>
      <p className="mt-1.5 whitespace-nowrap text-[13px] text-steel">{dateLabel}</p>
    </section>
  );
}
