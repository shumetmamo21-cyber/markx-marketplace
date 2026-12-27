import { ADDIS_OFFSET_MS } from "./ethiopian";
import { addisDay, formatClockTime, formatDayName } from "./day-words";
import type { components } from "./api/schema";
import { fill, type Locale, type Messages } from "./i18n";

export type Opening = components["schemas"]["OpeningOut"];
export type OpeningWords = Messages["opening"];

const DAY_MS = 86_400_000;

/** A moment that is still to come, as somebody says it: "today at 14:00", "tomorrow at 8:30",
 * "on Monday, 28 December at 8:30"; in Amharic with the Ethiopian day and clock. When a day
 * begins, only the day is said. */
export function sayWhen(iso: string, lang: Locale, t: OpeningWords, now: Date = new Date()): string {
  const at = new Date(iso);
  const time = formatClockTime(iso, lang);
  const day = addisDay(at);
  const begins = (at.getTime() + ADDIS_OFFSET_MS) % DAY_MS === 0;
  if (day === addisDay(now)) return fill(t.today, { time });
  if (day === addisDay(new Date(now.getTime() + DAY_MS))) return begins ? t.tomorrowAll : fill(t.tomorrow, { time });
  return fill(begins ? t.onDayAll : t.onDay, { day: formatDayName(day, lang), time });
}

/** What a buyer reads of a shop's hours before ordering, and on the order's own page while it
 * waits (D-171). `good`: it is open. */
export function openingWords(opening: Opening, lang: Locale, t: OpeningWords, now: Date = new Date()): { good: boolean; words: string } {
  if (opening.state === "open") {
    if (opening.takes_orders) return { good: true, words: t.open };
    // Its next hours are too far away for an answer (D-171).
    const again = opening.orders_from ? fill(t.ordersFrom, { when: sayWhen(opening.orders_from, lang, t, now) }) : "";
    return { good: false, words: [t.openNotNow, again].filter(Boolean).join(" ") };
  }
  if (opening.state === "away") {
    return { good: false, words: opening.back_on ? fill(t.awayUntil, { day: formatDayName(opening.back_on, lang) }) : t.awayNoDay };
  }
  const rest = lang === "am" ? opening.rest_day_am : opening.rest_day_en;
  const closed = rest ? fill(t.closedFor, { day: rest }) : t.closed;
  const opens = opening.opens_at ? fill(opening.takes_orders ? t.opensAndAnswers : t.opens, { when: sayWhen(opening.opens_at, lang, t, now) }) : "";
  const from = !opening.takes_orders && opening.orders_from ? fill(t.ordersFrom, { when: sayWhen(opening.orders_from, lang, t, now) }) : "";
  return { good: false, words: [closed, opens, from].filter(Boolean).join(" ") };
}
