// Formatting that every screen shares (blueprint I.3, I.7). Money arrives
// from the API in whole santim and is never computed here.
import { WEEKDAYS_AM, addisParts, ethiopianClockText, ethiopianDateText, toEthiopian } from "./ethiopian";
import type { Locale } from "./i18n";

export { formatPrice } from "./price";

/** How many: "1,234" in both languages, like the prices. */
export function formatCount(count: number): string {
  return new Intl.NumberFormat("en-US").format(count);
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

/** How long ago, in words: "3 hours ago", "ከ3 ሰዓት በፊት". */
export function timeAgo(iso: string, locale: Locale, now: Date = new Date()): string {
  const seconds = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 1000));
  const format = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  for (const [unit, size] of UNITS) {
    if (seconds >= size) return format.format(-Math.floor(seconds / size), unit);
  }
  return format.format(0, "minute");
}

const ADDIS = "Africa/Addis_Ababa";

/** A date and time in Addis Ababa, where every MarkX shop is. In Amharic
 * (blueprint C-05, I.7): the Ethiopian date, the Gregorian date in brackets,
 * then the time on the Ethiopian clock, "13 ኅዳር 2019 (22 ኖቬም 2026) ጥዋት 3:30"
 * for 9:30 in the morning. English is unchanged: "22 Nov 2026, 09:30". */
export function formatDateTime(iso: string, locale: Locale): string {
  if (locale !== "am") {
    return new Intl.DateTimeFormat("en-GB", { timeZone: ADDIS, dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
  }
  const here = addisParts(iso);
  const gregorian = new Intl.DateTimeFormat("am-ET", { timeZone: ADDIS, dateStyle: "medium" }).format(new Date(iso));
  return `${ethiopianDateText(toEthiopian(here.year, here.month, here.day))} (${gregorian}) ${ethiopianClockText(here.hour, here.minute)}`;
}

const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** A calendar day the API sends as YYYY-MM-DD (a document's expiry, a week's
 * first day). In Amharic the Ethiopian date with the Gregorian one in
 * brackets, "7 ኅዳር 2019 (16 ኖቬም 2026)"; in English "16 Nov 2026". Anything
 * that is not such a day is shown as it came. */
export function formatDate(day: string, locale: Locale): string {
  const match = ISO_DAY.exec(day);
  if (!match) return day;
  const [year, month, date] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const noon = new Date(Date.UTC(year, month - 1, date, 12));
  if (noon.getUTCMonth() !== month - 1 || noon.getUTCDate() !== date) return day;
  // Noon UTC is the same calendar day everywhere from UTC-11 to UTC+11, Addis Ababa included.
  const gregorian = new Intl.DateTimeFormat(locale === "am" ? "am-ET" : "en-GB", { timeZone: "UTC", dateStyle: "medium" }).format(noon);
  if (locale !== "am") return gregorian;
  return `${ethiopianDateText(toEthiopian(year, month, date))} (${gregorian})`;
}

/** The day of a moment ("2026-12-22T06:00:54Z"), as it was in Addis Ababa. */
export function formatDay(iso: string, locale: Locale): string {
  return formatDate(addisDay(new Date(iso)), locale);
}

/** Whether a moment has passed. For server pages rendered per request, where
 * "now" is the moment of that request. */
export function isPast(iso: string, now: Date = new Date()): boolean {
  return new Date(iso).getTime() < now.getTime();
}

/** Whole days since a moment, at least 0. For the same pages as `isPast`. */
export function daysSince(iso: string, now: Date = new Date()): number {
  return Math.max(0, Math.floor((now.getTime() - new Date(iso).getTime()) / 86_400_000));
}

/** A share the API computed (0 to 1) as a whole percentage, "87%". The page
 * shows it; the API decides what it measures. */
export function formatShare(share: number): string {
  return `${Math.round(Math.min(Math.max(share, 0), 1) * 100)}%`;
}

/** The calendar day in Addis Ababa as YYYY-MM-DD, for date fields. */
export function addisDay(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Addis_Ababa", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

/** An average rating from the API (1 to 5, two places) to one place, "4.5". */
export function formatRating(average: number): string {
  return (Math.round(average * 10) / 10).toFixed(1);
}

/** The time of a moment in Addis Ababa: "8:30"; in Amharic on the Ethiopian clock, "ጥዋት 2:30". */
export function formatClockTime(iso: string, locale: Locale): string {
  const { hour, minute } = addisParts(iso);
  return locale === "am" ? ethiopianClockText(hour, minute) : `${hour}:${String(minute).padStart(2, "0")}`;
}

/** A calendar day (YYYY-MM-DD) with its weekday and without the year: "Tuesday, 5 January"; in
 * Amharic the Ethiopian day with the Gregorian one, "ማክሰኞ፣ 27 ታኅሣሥ (5/1)". */
export function formatDayName(day: string, locale: Locale): string {
  const match = ISO_DAY.exec(day);
  if (!match) return day;
  const [year, month, date] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const noon = new Date(Date.UTC(year, month - 1, date, 12));
  if (locale !== "am") return new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "long", day: "numeric", month: "long" }).format(noon).replace(/^(\w+) /, "$1, ");
  const words = ethiopianDateText(toEthiopian(year, month, date)).split(" ").slice(0, 2).join(" ");
  return `${WEEKDAYS_AM[(noon.getUTCDay() + 6) % 7]}፣ ${words} (${date}/${month})`;
}

/** The names of the week's days, Monday first. */
export function weekdayNames(locale: Locale): string[] {
  if (locale === "am") return [...WEEKDAYS_AM];
  return ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
}

/** A clock time as the API stores it ("08:30") in words: "8:30", "ጥዋት 2:30"; "24:00" is midnight. */
export function formatHour(clock: string, locale: Locale): string {
  const [hour, minute] = clock.split(":").map(Number) as [number, number];
  return locale === "am" ? ethiopianClockText(hour % 24, minute) : `${hour}:${String(minute).padStart(2, "0")}`;
}

/** A whole hour of a rule, "8:00" or "20:00"; in Amharic on the Ethiopian clock, without
 * the "at" some parts of the day begin with: it stands after "from" and "until". */
export function formatClock(hour: number, locale: Locale): string {
  return locale === "am" ? ethiopianClockText(hour % 24, 0).replace(/^በ/, "") : `${hour}:00`;
}
