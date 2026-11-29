import { Moon, Sun } from "lucide-react";

import { t, useLanguage } from "../lib/i18n";
import { useTheme } from "../lib/theme";

export function ThemeToggle({ className = "" }: { className?: string }) {
  useLanguage();
  const [theme, setTheme] = useTheme();
  const next = theme === "night" ? "day" : "night";
  return (
    <button
      type="button"
      className={`grid h-9 w-9 shrink-0 place-items-center rounded-full text-faint transition hover:bg-mist hover:text-ink ${className}`}
      aria-label={next === "night" ? t("Switch to night theme", "切换到夜间主题") : t("Switch to day theme", "切换到白天主题")}
      title={next === "night" ? t("Night theme", "夜间主题") : t("Day theme", "白天主题")}
      onClick={() => setTheme(next)}
    >
      {theme === "night" ? <Sun className="h-4 w-4" aria-hidden /> : <Moon className="h-4 w-4" aria-hidden />}
    </button>
  );
}
