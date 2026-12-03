// Languages and their messages (blueprint F.1, I.7). The address carries the
// language: /am/... and /en/... Amharic is the default.
import type en from "../../messages/en.json";

export const LOCALES = ["am", "en"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "am";
export const LOCALE_COOKIE = "markx_lang";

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

/** The words before and after one placeholder, so a page can put a link in
 * its place: `around("Sold only by {store}", "store")` is
 * `["Sold only by ", ""]`. Without the placeholder, all of it comes first. */
export function around(message: string, key: string): [string, string] {
  const at = message.indexOf(`{${key}}`);
  if (at < 0) return [message, ""];
  return [message.slice(0, at), message.slice(at + key.length + 2)];
}

/** The API's error code in words, in the page's language; a generic line for
 * codes without a message, never the raw code. */
export function apiErrorText(t: Pick<Messages, "apiErrors">, code: string): string {
  return code in t.apiErrors ? t.apiErrors[code as keyof Messages["apiErrors"]] : t.apiErrors.unknown;
}
