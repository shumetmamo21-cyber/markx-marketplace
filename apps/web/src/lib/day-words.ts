import { addisParts, ethiopianClockText, ethiopianDateText, toEthiopian, WEEKDAYS_AM } from "./ethiopian";
import type { Locale } from "./i18n";

// The days and times of a shop's hours (D-171), in a file of its own: the checkout stands near the
// limit of what a page may weigh, and needs no more of `format.ts` than this.

const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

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

/** The calendar day in Addis Ababa as YYYY-MM-DD, for date fields. */
export function addisDay(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Addis_Ababa", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}
