// The sizes and colours of a shop's own product (D-209), as its form and its page hold them. The words
// to press are those of the API (apps/api/markx/catalog/choices.py); a test holds the two together.
import { priceToSantim } from "./amounts";
import type { components } from "./api/schema";
import { fill } from "./i18n";

export type Kind = "size" | "colour" | "own";
export const KINDS: readonly Kind[] = ["size", "colour", "own"];
export const WAYS_MAX = 2;
export const WORD_MAX = 24;
export const CHOICES_MAX = 60;
export const LETTERS = ["XS", "S", "M", "L", "XL", "XXL", "XXXL"] as const;
export const NUMBERS = ["36", "37", "38", "39", "40", "41", "42", "43", "44", "45", "46"] as const;
export const COLOURS = ["black", "white", "grey", "brown", "beige", "red", "pink", "orange", "yellow", "green", "blue", "purple", "gold", "silver"] as const;
export type Colour = (typeof COLOURS)[number];
export const isColour = (word: string): word is Colour => (COLOURS as readonly string[]).includes(word);

/** What stands in the form. `counts` and `prices` by the words of one choice (`keyOf`), as typed. */
export type Sizes = { on: boolean; kinds: Kind[]; name: string; words: Record<Kind, string[]>; counts: Record<string, string>; prices: Record<string, string> };

export const NO_SIZES: Sizes = { on: false, kinds: ["size"], name: "", words: { size: [], colour: [], own: [] }, counts: {}, prices: {} };

const APART = "\u001f";
export const keyOf = (words: readonly string[]) => words.join(APART);

/** Every choice that the chosen words make: each size in each colour, in the order of the words. */
export function choicesOf({ kinds, words }: Pick<Sizes, "kinds" | "words">): string[][] {
  const ways = kinds.map((kind) => words[kind]);
  if (!ways.length || ways.some((way) => !way.length)) return [];
  return ways.reduce<string[][]>((made, way) => made.flatMap((before) => way.map((word) => [...before, word])), [[]]);
}

/** A word is there once: "xl" is "XL". */
export function withWord(words: readonly string[], word: string): string[] {
  const cleaned = word.trim().replace(/\s+/g, " ").slice(0, WORD_MAX);
  return !cleaned || words.some((one) => one.toLowerCase() === cleaned.toLowerCase()) ? [...words] : [...words, cleaned];
}

/** In the order of the usual row, and behind it the shop's own words. */
export function inOrder(words: readonly string[], usual: readonly string[]): string[] {
  const place = (word: string) => (usual.indexOf(word) + 1 || usual.length + 1);
  return [...words].sort((a, b) => place(a) - place(b));
}

type ChoiceIn = components["schemas"]["ChoiceIn"];
type DiffersIn = components["schemas"]["DiffersIn"];

/** As the API takes it. A choice without a number is one that the shop never has; made to order, each
 * counts. `price`: a choice that costs what all cost has no price of its own. */
export function sizesRequest(sizes: Sizes, madeToOrder: boolean): { differs_in: DiffersIn[]; choices: ChoiceIn[] } {
  if (!sizes.on) return { differs_in: [], choices: [] };
  const own = (kind: Kind) => (kind === "own" ? { kind, name: sizes.name.trim() || null } : { kind });
  return {
    differs_in: sizes.kinds.map(own) as DiffersIn[],
    choices: choicesOf(sizes).flatMap((words) => {
      const typed = (sizes.counts[keyOf(words)] ?? "").trim();
      if (!madeToOrder && typed === "") return [];
      const price = (sizes.prices[keyOf(words)] ?? "").trim();
      return [{ words, quantity: madeToOrder ? null : Number(typed), price_santim: price ? (priceToSantim(price) ?? 0) : null }];
    }),
  };
}

type Listing = Pick<components["schemas"]["SellerListingDetailOut"], "differs_in" | "choices">;

/** The sizes of a product that is there, to be changed. Its counts stay out of it (`counts: false`) in a
 * copy for another product, which has pieces of its own. */
export function sizesOf({ differs_in, choices }: Listing, counts = true): Sizes {
  if (!differs_in?.length || !choices?.length) return NO_SIZES;
  const kinds = differs_in.map((way) => way.kind);
  const words: Record<Kind, string[]> = { size: [], colour: [], own: [] };
  const out: Sizes = { on: true, kinds, name: differs_in.find((way) => way.kind === "own")?.name ?? "", words, counts: {}, prices: {} };
  for (const choice of choices) {
    const its = choice.kept ?? choice.words;
    its.forEach((word, at) => {
      const kind = kinds[at];
      if (kind && !words[kind].includes(word)) words[kind].push(word);
    });
    if (counts) out.counts[keyOf(its)] = String(choice.on_hand);
    if (choice.own_price) out.prices[keyOf(its)] = String(choice.price_santim / 100);
  }
  return out;
}

/** What the phone kept of it (`lib/listing-draft.ts`); nothing where that cannot be read. */
export function sizesKept(kept: string | undefined): Sizes | null {
  try {
    const read = JSON.parse(kept ?? "") as Partial<Sizes>;
    const lists = KINDS.every((kind) => Array.isArray(read.words?.[kind]));
    return typeof read.on === "boolean" && Array.isArray(read.kinds) && lists && read.counts && read.prices ? { ...NO_SIZES, ...read } : null;
  } catch {
    return null;
  }
}

/** One choice as the page of a product has it. */
export type OneOf = { words: string[]; there: boolean };

/** Of one way in which a product differs: every word, and whether something of it is there with what is
 * chosen beside it. `gone`: nothing of it is left at all. */
export function wordsToChoose(picks: readonly OneOf[], at: number, chosen: readonly (string | null)[]): { word: string; there: boolean; gone: boolean }[] {
  const beside = (one: OneOf) => chosen.every((word, other) => other === at || word === null || one.words[other] === word);
  return [...new Set(picks.map((one) => one.words[at] ?? ""))].map((word) => {
    const its = picks.filter((one) => one.words[at] === word && one.there);
    return { word, there: its.some(beside), gone: its.length === 0 };
  });
}

/** What stands chosen after a press: the other choice gives way where nothing is left of the two. */
export function afterPress(picks: readonly OneOf[], chosen: readonly (string | null)[], at: number, word: string): (string | null)[] {
  const now = chosen.map((one, other) => (other === at ? word : one));
  const fits = picks.some((one) => one.there && now.every((each, other) => each === null || one.words[other] === each));
  return fits ? now : now.map((one, other) => (other === at ? one : null));
}

/** What a shop's own product costs in the shop's lists: "from" where some of its sizes cost more. */
export function priceOfSizes(row: { price_santim: number; choices?: readonly { price_santim: number }[] }, one: (santim: number) => string, from: string): string {
  const prices = row.choices?.length ? row.choices.map((each) => each.price_santim) : [row.price_santim];
  const lowest = Math.min(...prices);
  return Math.max(...prices) > lowest ? fill(from, { price: one(lowest) }) : one(lowest);
}
