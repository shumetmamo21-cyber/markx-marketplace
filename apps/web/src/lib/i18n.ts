// Languages and their messages (blueprint F.1, I.7). The address carries the
// language: /am/... and /en/... Amharic is the default.
import type en from "../../messages/en.json";
import { BRAND, BRAND_AM } from "./called";

export const LOCALES = ["am", "en"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "am";

export type Messages = typeof en;

export function isLocale(value: string): value is Locale {
  return (LOCALES as readonly string[]).includes(value);
}

export function otherLocale(locale: Locale): Locale {
  return locale === "am" ? "en" : "am";
}

/** Fill `{name}` placeholders in a message. */
export function fill(message: string, values: Record<string, string | number>): string {
  return message.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in values ? String(values[key]) : match,
  );
}

/** Several things in a row, with the comma of the language: "Bole, Oromia", "ቦሌ፣ ኦሮሚያ" (D-200). */
export function listed(several: readonly (string | null | undefined)[], lang: Locale): string {
  return several.filter(Boolean).join(lang === "am" ? "፣ " : ", ");
}

/** The words before and after one placeholder, so a page can put a link in
 * its place: `around("Sold only by {store}", "store")` is
 * `["Sold only by ", ""]`. Without the placeholder, all of it comes first. */
export function around(message: string, key: string): [string, string] {
  const at = message.indexOf(`{${key}}`);
  if (at < 0) return [message, ""];
  return [message.slice(0, at), message.slice(at + key.length + 2)];
}

/** The whole error table, or only the part a component can need, as long as
 * it has the generic line (`reportTexts` gives a report form its part). */
export type ErrorTexts = { apiErrors: Partial<Messages["apiErrors"]> & Pick<Messages["apiErrors"], "unknown"> };

// What the front door says to a page that was open while the site moved to its own name (D-197). Every
// page can meet it, and most parts have only their own share of the table, so it stands here (D-201).
const MOVED = {
  en: `${BRAND} has a new address now. Open this page again, or the link that led you here: it leads you there.`,
  am: `${BRAND_AM} አዲስ አድራሻ አለው። ይህን ገጽ፣ ወይም ወደዚህ ያመጣዎትን ሊንክ እንደገና ይክፈቱ፤ ወደዚያ ይመራዎታል።`,
};

/** The API's error code in words, in the page's language; a generic line for
 * codes without a message, never the raw code. Only the table's own words:
 * a code such as "constructor" is not one of them. */
export function apiErrorText(t: ErrorTexts, code: string): string {
  if (code === "site_moved" && typeof document !== "undefined") return MOVED[document.documentElement.lang === "en" ? "en" : "am"];
  const texts: Partial<Record<string, string>> = t.apiErrors;
  return (Object.prototype.hasOwnProperty.call(texts, code) ? texts[code] : undefined) ?? t.apiErrors.unknown;
}
