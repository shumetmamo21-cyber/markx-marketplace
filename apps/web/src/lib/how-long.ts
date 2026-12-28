// How long a delivery takes, in words (D-180): a rider in the same town brings it within hours, a bus
// to another town within days.
import { fill, type Messages } from "./i18n";

export type TimeWords = Pick<Messages, "time">;

/** Whole days from two on are said as days. */
export function howLong(hours: number, t: TimeWords): string {
  return hours >= 48 && hours % 24 === 0 ? fill(t.time.days, { count: hours / 24 }) : fill(t.time.hours, { count: hours });
}
