import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";

import { isLocale, type Locale, type Messages } from "./i18n";
import { ONLY_MARKX } from "./link-card";
import { getMessages } from "./messages";

type Name = (t: Messages, lang: Locale) => string | undefined | Promise<string | undefined>;

/** What a page reads for its title, or nothing when MarkX does not answer.
 * Without this the title fails together with the page, and the page that says
 * so in its place has none at all: whoever hears it read is not told where
 * they are. "Not found" goes on to Next.js, which has a page for it. */
export async function ifAnswered<What>(read: () => What | Promise<What>): Promise<What | undefined> {
  try {
    return await read();
  } catch (error) {
    unstable_rethrow(error);
    return undefined;
  }
}

/** What a page about a person's own things says of itself (D-124): its name,
 * in the page's language, for the browser's tab, its history and whoever
 * hears the page read; and that it is nothing for search engines, and nothing for
 * a chat in which somebody sends its address (D-141). A name that is not known
 * leaves the site's own title. */
export async function titled(params: Promise<{ lang: string }>, name: Name): Promise<Metadata> {
  const { lang } = await params;
  const robots = { index: false };
  const title = isLocale(lang) ? await ifAnswered(async () => name(await getMessages(lang), lang)) : undefined;
  return { ...ONLY_MARKX, robots, ...(title ? { title } : {}) };
}

/** The same for a screen of the Seller centre, which it names too: a shop has
 * orders and reviews, and so has the person who runs it. */
export function shopTitled(params: Promise<{ lang: string }>, name: Name): Promise<Metadata> {
  return titled(params, async (t, lang) => {
    const own = await name(t, lang);
    return own && `${own} · ${t.seller.title}`;
  });
}

/** The same for a page of the staff area (D-148). */
export function staffTitled(params: Promise<{ lang: string }>, name: Name): Promise<Metadata> {
  return titled(params, async (t, lang) => {
    const own = await name(t, lang);
    return own && `${own} · ${t.admin.title}`;
  });
}
