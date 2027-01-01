// MarkX inside Telegram (D-202): the links that open it there, and where one leads. The API makes the
// same links for the bot and for a shop's price list (`apps/api/markx/inside/links.py`).
import { DEFAULT_LOCALE, isLocale, type Locale } from "./i18n";
import { safeNext } from "./safe-next";
import type { ShareKind } from "./share";

/** What Telegram takes behind `startapp=`, and how much of it. */
const TAKES = /^[A-Za-z0-9_-]{1,512}$/;
const SLUG = "[a-z0-9]+(?:-[a-z0-9]+)*";

/** `t.me/<bot>?startapp=…`, which opens the shop or the product inside Telegram, or null where it
 * cannot: the bot is not prepared for it, or the address is too long for one. */
export function insideLink(bot: string | null | undefined, lang: Locale, kind: ShareKind, slug: string): string | null {
  const where = `${lang}_${kind === "store" ? "s" : "p"}_${slug}`;
  return bot && TAKES.test(where) ? `https://t.me/${bot}?startapp=${where}` : null;
}

/** The same to any page, by its address on this site. */
export function insidePage(bot: string | null | undefined, path: string): string | null {
  const [, lang, rest] = /^\/(am|en)(?:\/(.*))?$/.exec(path) ?? [];
  if (!bot || !lang) return null;
  const packed = btoa(String.fromCharCode(...new TextEncoder().encode(rest ?? ""))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const where = `${lang}_x_${packed}`;
  return TAKES.test(where) ? `https://t.me/${bot}?startapp=${where}` : null;
}

const unpack = (packed: string): string | null => {
  try {
    const bytes = atob(packed.replace(/-/g, "+").replace(/_/g, "/"));
    return new TextDecoder("utf-8", { fatal: true }).decode(Uint8Array.from(bytes, (one) => one.charCodeAt(0)));
  } catch {
    return null;
  }
};

/** The page that a link names, or null when it names none. Whoever made the link, it only ever leads
 * to a page of this site. */
export function whereItLeads(start: string | null | undefined): string | null {
  if (!start || !TAKES.test(start)) return null;
  const product = new RegExp(`^(am|en)_p_(${SLUG})(?:_([0-9a-f]{32}))?$`).exec(start);
  if (product) {
    const [, lang, slug, version] = product;
    const variant = version?.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5");
    return `/${lang}/p/${slug}${variant ? `?variant=${variant}` : ""}`;
  }
  const shop = new RegExp(`^(am|en)_s_(${SLUG})$`).exec(start);
  if (shop) return `/${shop[1]}/s/${shop[2]}`;
  const [, lang, packed] = /^(am|en)_x_([A-Za-z0-9_-]*)$/.exec(start) ?? [];
  if (!lang) return null;
  const rest = unpack(packed ?? "");
  return rest === null ? null : onlyHere(`/${lang}/${rest}`.replace(/\/$/, ""));
}

/** A page of this site below a language, never the entry itself. */
function onlyHere(path: string): string | null {
  const safe = safeNext(path, "");
  return /^\/(am|en)(?:[/?#]|$)/.test(safe) && !/^\/(am|en)\/tg(?:[/?#]|$)/.test(safe) && !/^[^?#]*\/\//.test(safe) ? safe : null;
}

/** What Telegram puts behind the # of the page that it opens. */
export type Launch = { data: string; version: string; platform: string; start: string | null; language: Locale };

/** Read from the address of the page; null when Telegram did not open it. */
export function readLaunch(hash: string, search: string): Launch | null {
  const given = new URLSearchParams(hash.replace(/^#/, ""));
  const data = given.get("tgWebAppData");
  if (!data) return null;
  const signed = new URLSearchParams(data);
  const start = signed.get("start_param") ?? new URLSearchParams(search).get("tgWebAppStartParam");
  let code = "";
  try {
    code = String((JSON.parse(signed.get("user") ?? "{}") as { language_code?: unknown }).language_code ?? "");
  } catch {
    // no name of a language, then
  }
  return { data, version: given.get("tgWebAppVersion") ?? "6.0", platform: given.get("tgWebAppPlatform") ?? "unknown", start, language: code.startsWith("en") ? "en" : "am" };
}

/** Where the entry goes on to: what the link names, what a button of the bot asked for, or the home
 * page, in the language the visitor chose last or that of their Telegram. */
export function goesOnTo({ start, to, chosen, language }: { start: string | null | undefined; to: string | null | undefined; chosen?: string; language?: Locale }): string {
  const lang = chosen && isLocale(chosen) ? chosen : (language ?? DEFAULT_LOCALE);
  return whereItLeads(start) ?? (to ? onlyHere(to) : null) ?? `/${lang}`;
}

/** The first name in Telegram's start-up data, only to say it: nothing is decided by it. */
export function firstName(data: string): string {
  try {
    const user = JSON.parse(new URLSearchParams(data).get("user") ?? "{}") as { first_name?: unknown };
    return typeof user.first_name === "string" ? user.first_name.trim().slice(0, 40) : "";
  } catch {
    return "";
  }
}
