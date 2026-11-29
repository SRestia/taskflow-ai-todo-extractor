import { useSyncExternalStore } from "react";

export type Language = "en" | "zh";

const STORAGE_KEY = "taskflow-language";
const listeners = new Set<() => void>();
let language: Language = readStoredLanguage();

function readStoredLanguage(): Language {
  try {
    return localStorage.getItem(STORAGE_KEY) === "zh" ? "zh" : "en";
  } catch {
    return "en";
  }
}

export function currentLanguage(): Language {
  return language;
}

export function setLanguage(next: Language) {
  language = next;
  document.documentElement.lang = next === "zh" ? "zh-CN" : "en";
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // Storage can be unavailable (private mode); the language still applies for this visit.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Subscribes a component to language changes. Pages under AppShell are remounted on a change. */
export function useLanguage(): [Language, (language: Language) => void] {
  return [useSyncExternalStore(subscribe, currentLanguage, () => "en"), setLanguage];
}

/** Picks the string for the current language: t("Save", "保存"). */
export function t(en: string, zh: string): string {
  return language === "zh" ? zh : en;
}

/** Locale for Intl date formatting in the current language. */
export function dateLocale(): string {
  return language === "zh" ? "zh-CN" : "en-AU";
}

if (typeof document !== "undefined") document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
