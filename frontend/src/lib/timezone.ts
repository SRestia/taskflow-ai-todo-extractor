import { Temporal } from "@js-temporal/polyfill";

export const DEFAULT_TIME_ZONE = "Australia/Sydney";

export function deviceTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || DEFAULT_TIME_ZONE;
}

export function availableTimeZones(): string[] {
  const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  return Array.from(new Set(["UTC", DEFAULT_TIME_ZONE, deviceTimeZone(), ...zones])).sort();
}

export function todayKey(zone: string): string {
  return Temporal.Now.zonedDateTimeISO(zone).toPlainDate().toString();
}

export function dateKeyForInstant(value: string, zone: string): string {
  return Temporal.Instant.from(value).toZonedDateTimeISO(zone).toPlainDate().toString();
}

export function minuteForInstant(value: string, zone: string): number {
  const local = Temporal.Instant.from(value).toZonedDateTimeISO(zone);
  return local.hour * 60 + local.minute;
}

export function startOfDayIso(dateKey: string, zone: string): string {
  return Temporal.PlainDate.from(dateKey).toPlainDateTime("00:00").toZonedDateTime(zone).toInstant().toString();
}

export function toDateTimeInputValue(value: string | null, zone: string): string {
  if (!value) return "";
  return Temporal.Instant.from(value).toZonedDateTimeISO(zone).toPlainDateTime().toString({ smallestUnit: "minute" });
}

export function localDateTimeToIso(value: string, zone: string): string {
  return Temporal.PlainDateTime.from(value).toZonedDateTime(zone, { disambiguation: "reject" }).toInstant().toString();
}

export function oneHourAfter(value: string | null, zone: string): string {
  if (!value) return "";
  return toDateTimeInputValue(Temporal.Instant.from(value).add({ hours: 1 }).toString(), zone);
}
