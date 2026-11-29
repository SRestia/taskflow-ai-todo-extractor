import { useSyncExternalStore } from "react";

export type Theme = "day" | "night";

const STORAGE_KEY = "taskflow-theme";
const PAPER: Record<Theme, string> = { day: "#ebe9e2", night: "#171c20" };
const listeners = new Set<() => void>();

export function currentTheme(): Theme {
  return document.documentElement.dataset.theme === "night" ? "night" : "day";
}

export function setTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // Storage can be unavailable (private mode); the theme still applies for this visit.
  }
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", PAPER[theme]);
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useTheme(): [Theme, (theme: Theme) => void] {
  return [useSyncExternalStore(subscribe, currentTheme, () => "day"), setTheme];
}
