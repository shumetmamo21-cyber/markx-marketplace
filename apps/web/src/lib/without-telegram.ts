import type { Messages } from "./i18n";

type Texts = { [key: string]: string | Texts };

const over = (texts: Texts, other: Texts): Texts =>
  Object.fromEntries(Object.entries(texts).map(([key, text]) => {
    const instead = other[key];
    if (instead === undefined) return [key, text];
    return [key, typeof text === "object" && typeof instead === "object" ? over(text, instead) : instead];
  }));

/** The messages of a server on which Telegram is switched off (D-200). What stands in
 * `withoutTelegram`, under the same names, takes the place of the usual words; an empty text is a
 * sentence that is then not said at all. */
export function withoutTelegram(t: Messages): Messages {
  return over(t as unknown as Texts, t.withoutTelegram as unknown as Texts) as unknown as Messages;
}
