import type { Metadata } from "next";

import { BRAND } from "./brand";
import { LOCALES, type Locale, type Messages } from "./i18n";
import { publicOrigin } from "./share";

// What a chat shows when somebody sends a link (D-141): Telegram, WhatsApp and
// Facebook read these lines of the page's head. No price on a card: it stays as it was
// when the link was sent (PROVISIONAL P-141-1).

/** MarkX's own picture, for every public page without one of its own. Drawn once
 * (`brand/make.py`), 1200 × 630. */
const OWN_CARD = "/card.png";
export const CARD = { width: 1200, height: 630 } as const;

/** Names that only stand for the server's number, or for no real site: the same list as in
 * `apps/api/markx/core/addresses.py`. */
const NUMBERED = /(?:\.(?:sslip\.io|nip\.io|xip\.io|localhost|local|invalid|test)|^[^.]*|^[\d.]+|^\[.*\])$/;

/** Whether search engines may list this site. One word of the server
 * (`MARKX_SEARCH_ENGINES=allow`, `deploy.sh search-engines open`), and only at a domain of its own
 * (D-197): at the address made of the server's number they are asked not to, on every page
 * (`proxy.ts`), whatever the setting says. A chat may read the pages all the same: `robots.txt`
 * closes nothing. */
export function searchEnginesMayList(env: { MARKX_SEARCH_ENGINES?: string; MARKX_PUBLIC_ORIGIN?: string; NODE_ENV?: string }): boolean {
  const origin = publicOrigin(env);
  return (env.MARKX_SEARCH_ENGINES ?? "").trim() === "allow" && origin !== null && !NUMBERED.test(new URL(origin).hostname);
}

/** The address every relative one in the head stands on. */
export function siteAddress(): URL | undefined {
  const origin = publicOrigin(process.env);
  return origin ? new URL(origin) : undefined;
}

/** The first words of a text, on one line: a card has room for no more, and a page
 * carries them several times. */
export function firstWords(text: string | null | undefined, most = 200): string | undefined {
  const line = (text ?? "").replace(/\s+/g, " ").trim();
  if (line.length <= most) return line || undefined;
  const cut = line.slice(0, most);
  const word = cut.lastIndexOf(" ");
  return `${(word > most / 2 ? cut.slice(0, word) : cut).replace(/[\ud800-\udbff]$/, "")}…`;
}

type Card = {
  lang: Locale;
  t: Pick<Messages, "brand" | "meta">;
  /** The page's address without its language: "/p/samsung-a15". */
  path: string;
  /** Undefined: the site's own title. */
  title?: string;
  description?: string;
  /** Its own picture, 1200 × 630; without one MarkX's. */
  picture?: string;
};

/** The head of a page that everybody may open: its card, and where its two languages
 * are. */
export function publicPage({ lang, t, path, title, description: text, picture }: Card): Metadata {
  const description = firstWords(text);
  const at = (language: string) => `/${language}${path}`;
  return {
    ...(title ? { title } : {}),
    ...(description ? { description } : {}),
    alternates: { canonical: at(lang), languages: Object.fromEntries(LOCALES.map((one) => [one, at(one)])) },
    openGraph: {
      type: "website",
      siteName: t.brand.wordmark,
      locale: lang === "am" ? "am_ET" : "en_US",
      url: at(lang),
      title: title ?? t.meta.title,
      description: description ?? t.meta.description,
      images: [{ url: picture ?? OWN_CARD, ...CARD }],
    },
    twitter: { card: "summary_large_image" },
  };
}

/** The head of a page about a person, an order, a team or the staff: a link to it says
 * "MarkX" in a chat and nothing else. A chat is never signed in, so for most of them it
 * reads the sign-in page. No line more than it needs: the account and checkout have
 * little room (F.1). */
export const ONLY_MARKX = {
  description: null,
  alternates: null,
  openGraph: { title: BRAND },
  twitter: null,
} satisfies Metadata;

/** The same for a page about an order that opens without signing in: it names MarkX's
 * own picture, because some chats look for one on the page when none is named, and this
 * page has the photos of what somebody bought. */
export const ONLY_MARKX_AND_PICTURE = { title: BRAND, images: [OWN_CARD] };
