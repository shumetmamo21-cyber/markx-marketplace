// The name of this marketplace, from the one place in which it stands (D-196):
// `brand/name.json` at the top of the repository. `name.json` beside this file is its
// copy for the web app, made by `brand/make.py`, with the lines of the sign.
//
// In the messages the name is never written out: they have `[[brand]]`, `[[a brand]]`,
// `[[A brand]]` or `[[brand:am]]`, and `named` fills it in when they are read. What a person
// typed never goes through it.
import name from "./name.json";

export const BRAND: string = name.latin;
export const BRAND_AM: string = name.amharic;
/** Before the names of files that people download. */
export const FILE: string = name.file;
/** The first letters of an order's number, "MX": a new order's, and then those of the orders
 * from before a change of the name. */
export const SHORTS: readonly string[] = name.shorts;
/** What is drawn beside the name, in a square of 24: lines with a width, or filled shapes (0). */
export const SIGN: readonly { d: string; width: number }[] = name.sign;

/** "a MarkX" in the middle of an English sentence, and at its beginning. */
export const A_BRAND = `${name.article} ${BRAND}`;
export const A_BRAND_FIRST = A_BRAND.charAt(0).toUpperCase() + A_BRAND.slice(1);
const FILLED: Record<string, string> = {
  "[[brand]]": BRAND,
  "[[a brand]]": A_BRAND,
  "[[A brand]]": A_BRAND_FIRST,
  "[[brand:am]]": BRAND_AM,
};
const MARKS = /\[\[(?:brand|[aA] brand|brand:am)\]\]/g;

/** The text with the name in it; of a group of messages, every text. */
export function named<T>(texts: T): T {
  if (typeof texts === "string") return texts.replace(MARKS, (mark) => FILLED[mark] ?? mark) as T;
  if (Array.isArray(texts)) return texts.map(named) as T;
  if (texts && typeof texts === "object") return Object.fromEntries(Object.entries(texts).map(([key, value]) => [key, named(value)])) as T;
  return texts;
}
