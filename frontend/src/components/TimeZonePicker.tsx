import { Check, Search } from "lucide-react";
import { useId, useMemo, useState } from "react";

import { t, useLanguage } from "../lib/i18n";
import { availableTimeZones, deviceTimeZone } from "../lib/timezone";

const suggestedZones = ["UTC", "Australia/Sydney", "Asia/Shanghai", "Asia/Tokyo", "Europe/London", "America/New_York", "America/Los_Angeles"];
const aliases: Record<string, string> = {
  "Australia/Sydney": "悉尼",
  "Asia/Shanghai": "Beijing China 北京 上海",
  "Asia/Tokyo": "东京",
  "Europe/London": "伦敦",
  "America/New_York": "纽约",
  "America/Los_Angeles": "洛杉矶",
};

function displayZone(zone: string): string {
  return zone === "Asia/Shanghai" ? t("Beijing, China (Asia/Shanghai)", "中国北京（Asia/Shanghai）") : zone;
}

type TimeZonePickerProps = {
  value: string;
  onChange: (zone: string) => void;
  label: string;
  className?: string;
  disabled?: boolean;
};

export function TimeZonePicker({ value, onChange, label, className = "", disabled = false }: TimeZonePickerProps) {
  useLanguage();
  const listId = useId();
  const [isOpen, setIsOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const zones = useMemo(() => availableTimeZones(), []);
  const matches = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    if (!query) {
      return Array.from(new Set([value, deviceTimeZone(), ...suggestedZones])).filter((zone) => zones.includes(zone));
    }
    return zones.filter((zone) => `${zone.replaceAll("_", " ")} ${aliases[zone] ?? ""}`.toLocaleLowerCase().includes(query)).slice(0, 50);
  }, [search, value, zones]);

  const selectZone = (zone: string) => {
    onChange(zone);
    setIsOpen(false);
    setSearch("");
    setActiveIndex(0);
  };

  return (
    <div className={`relative ${className}`}>
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-steel" aria-hidden />
        <input
          className="toolbar-control w-full pl-9"
          type="search"
          value={isOpen ? search : displayZone(value)}
          placeholder={t("Search city or time zone", "搜索城市或时区")}
          aria-label={label}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={isOpen}
          aria-controls={listId}
          aria-activedescendant={isOpen && matches.length ? `${listId}-${activeIndex}` : undefined}
          disabled={disabled}
          onFocus={() => { setIsOpen(true); setSearch(""); setActiveIndex(0); }}
          onBlur={() => setIsOpen(false)}
          onChange={(event) => { setSearch(event.target.value); setActiveIndex(0); }}
          onKeyDown={(event) => {
            if (event.key === "Escape") { setIsOpen(false); event.currentTarget.blur(); }
            if (event.key === "ArrowDown" && matches.length) { event.preventDefault(); setActiveIndex((index) => Math.min(index + 1, matches.length - 1)); }
            if (event.key === "ArrowUp" && matches.length) { event.preventDefault(); setActiveIndex((index) => Math.max(index - 1, 0)); }
            if (event.key === "Enter" && isOpen && matches.length) { event.preventDefault(); selectZone(matches[activeIndex]); }
          }}
        />
      </div>
      {isOpen ? (
        <div id={listId} role="listbox" aria-label={label} className="absolute z-50 mt-1 max-h-60 w-full overflow-y-auto rounded-lg border border-line bg-cloud p-1 shadow-soft">
          {matches.length ? matches.map((zone, index) => (
            <button
              id={`${listId}-${index}`}
              key={zone}
              type="button"
              role="option"
              aria-selected={zone === value}
              className={`flex w-full items-center justify-between gap-2 rounded px-2 py-2 text-left text-sm hover:bg-mist ${index === activeIndex ? "bg-mist" : ""}`}
              onPointerDown={(event) => event.preventDefault()}
              onClick={() => selectZone(zone)}
            >
              <span className="min-w-0 truncate">{displayZone(zone)}</span>
              {zone === value ? <Check className="h-4 w-4 shrink-0 text-sea" aria-hidden /> : null}
            </button>
          )) : <p className="px-2 py-3 text-sm text-steel">{t("No matching time zones", "没有匹配的时区")}</p>}
        </div>
      ) : null}
    </div>
  );
}
