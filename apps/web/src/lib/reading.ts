import type { ErrorTexts, Messages } from "./i18n";

// Somebody reads all the Amharic (D-157): the words of its pages, and what a better text
// must keep.

export type ReadingWords = { reading: Messages["reading"] } & ErrorTexts;

/** The words these pages need, and of the refusals only those they can get. */
export function readingWords(t: Pick<Messages, "reading" | "apiErrors">): ReadingWords {
  const { unknown, network_unavailable, server_unavailable, rate_limited, not_authenticated, permission_denied, validation_failed } = t.apiErrors;
  const r = t.reading;
  return {
    reading: r,
    apiErrors: Object.assign({
      unknown, network_unavailable, server_unavailable, rate_limited, not_authenticated, permission_denied, validation_failed,
    }, {
      reading_link_ended: r.linkEnded, reading_text_changed: r.changed, reading_same: r.same, reading_not_amharic: r.notAmharic,
      reading_correction_gone: r.correctionGone,
    }),
  };
}

/** What MarkX fills in, such as `{count}`: each once. */
export const bracketsIn = (text: string): string[] => [...new Set(text.match(/\{\w+\}/g) ?? [])];

export type Wrong = { kind: "missing" | "new"; names: string[] } | { kind: "same" | "notAmharic" } | null;

/** Without the signs that nobody sees, as the API keeps it (`_UNSEEN` in
 * `markx/amharic/service.py`). */
export const seen = (better: string): string => better.replace(/\r\n/g, "\n").replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u2028\u2029\u200e\u200f\u202a-\u202e\ufeff]/g, " ").trim();

/** What is wrong with a better text, said while it is written; the API checks the same
 * (`markx/amharic/service.py`). */
export function wrongWith(text: string, better: string): Wrong {
  const now = seen(better);
  const [had, has] = [bracketsIn(text), bracketsIn(now)];
  const missing = had.filter((name) => !has.includes(name));
  if (missing.length) return { kind: "missing", names: missing };
  const added = has.filter((name) => !had.includes(name));
  if (added.length) return { kind: "new", names: added };
  const loose = now.replace(/\{\w+\}/g, "").match(/[{}][^\s{}]*/g);
  if (loose) return { kind: "new", names: loose };
  if (!/[\u1200-\u135a]/.test(now)) return { kind: "notAmharic" };
  return now === text ? { kind: "same" } : null;
}

/** The token of a reader's link stands after the "#" and never reaches a server with the page. */
export const readerToken = (hash: string): string | null => /^#([0-9a-f]{64})$/.exec(hash)?.[1] ?? null;

const LINK = /^(https?:\/\/[^/?#]+)\/(am|en)\/reading#[0-9a-f]{64}$/;
/** Only a link of this very site is ever shown. */
export const safeReaderLink = (link: string | null | undefined, origin: string): string | null => (link && LINK.exec(link)?.[1] === origin ? link : null);

/** A chapter's number out of an address; anything else is the list of the chapters. */
export function chapterIn(value: string | string[] | undefined): number | null {
  return typeof value === "string" && /^[1-9][0-9]{0,3}$/.test(value) ? Number(value) : null;
}
