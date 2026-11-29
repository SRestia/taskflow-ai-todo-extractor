import { useLanguage } from "../lib/i18n";

/** Rhine-style label. Chinese adds the English name as a decorative suffix (60% opacity, hidden from assistive tech); English stays English only. */
export function Bi({ en, zh }: { en: string; zh: string }) {
  const [language] = useLanguage();
  return language === "zh" ? <>{zh}<i aria-hidden="true"> / {en}</i></> : <>{en}</>;
}
