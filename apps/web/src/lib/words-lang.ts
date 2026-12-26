import type { Locale } from "./i18n";

// A shop writes in Amharic or in English; one is enough (D-147). Where a language is
// missing, buyers read the other's words, and a screen reader is told which it is.

/** The language of a shop's words, by the letters that most of them have, as the API
 * decides it (`core/ethiopic.py`, `written_in`): Amharic with a brand's name in Latin
 * letters is Amharic. Null for words without letters. */
export function writtenIn(words: string): Locale | null {
  const ethiopic = words.match(/[\u1200-\u135a\u1380-\u138f]/g)?.length ?? 0;
  const latin = words.match(/[a-z]/gi)?.length ?? 0;
  if (!ethiopic && !latin) return null;
  return ethiopic >= latin ? "am" : "en";
}

/** The `lang` of a shop's words on a page in `page`; undefined where it is the page's own. */
export function langOf(words: string, page: Locale): Locale | undefined {
  const written = writtenIn(words);
  return written && written !== page ? written : undefined;
}

/** The words for the two fields of a form on a page in `page`. MarkX keeps a missing
 * language as a copy of the other one: words that are the same in both are one text, and it
 * stands in the page's own field, whatever its letters. So nothing old is left in the other
 * field when it is changed ("Samsung A15", written on the Amharic page, is no English that
 * somebody added). */
export function given(en: string, am: string, page: Locale): { en: string; am: string } {
  if (en !== am) return { en, am };
  return page === "am" ? { en: "", am } : { en, am: "" };
}

/** What a corrected title or description sends. `was` is one text for both languages and
 * only the page's own field has words: that field alone is sent, and MarkX tells a
 * correction (the same letters: both follow) from a translation (the other's letters: what
 * was there stays for its own readers). Else both are sent, and an empty one is taken away. */
export function corrected(was: { en: string; am: string }, now: { en: string; am: string }, page: Locale): { en?: string; am?: string } {
  const other = page === "am" ? "en" : "am";
  return was.en === was.am && !now[other] ? { [page]: now[page] } : now;
}

/** The first `most` signs of somebody's words, none of them cut in two: an emoji is two halves to
 * the browser, and one of them alone is no address. */
export const firstSigns = (words: string, most: number): string => Array.from(words).slice(0, most).join("");
