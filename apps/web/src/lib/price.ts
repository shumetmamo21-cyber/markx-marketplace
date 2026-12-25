// How a price is written, by itself (D-154): checkout needs prices and no dates, and the
// names of the months are a kilobyte. Everybody else takes it from `lib/format.ts`.
import type { Locale } from "./i18n";

const SANTIM_PER_BIRR = 100;

/** "ETB 12,500" in English, "12,500 ብር" in Amharic; santim only when present. */
export function formatPrice(santim: number, locale: Locale): string {
  const birr = santim / SANTIM_PER_BIRR;
  const digits = new Intl.NumberFormat("en-US", {
    minimumFractionDigits: santim % SANTIM_PER_BIRR === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(birr);
  return locale === "am" ? `${digits} ብር` : `ETB ${digits}`;
}
