// A shop's own posts as drafts of its products (D-210).
import { santimAsTyped } from "./amounts";
import type { components } from "./api/schema";
import type { Messages } from "./i18n";
import type { ListingValues } from "./listing-draft";
import { type Kind, NO_SIZES, type Sizes } from "./sizes";

export type Draft = components["schemas"]["PostDraftOut"];
export type Drafts = components["schemas"]["PostDraftsOut"];
export type Pasted = components["schemas"]["PastedOut"];

/** What can be missing, as the API names it (`posts/drafts.py`). */
export const MISSING = ["title", "price", "prices", "category", "several", "sold", "photo", "photo_failed", "condition", "pieces", "channel_held", "channel_refused", "choices_too_many"] as const;
export type Missing = (typeof MISSING)[number];
export const isMissing = (code: string): code is Missing => (MISSING as readonly string[]).includes(code);

/** Words that somebody writes with a comma between them, Amharic commas too. */
export const wordsOf = (typed: string): string[] => [...new Set(typed.split(/[,،፣፤;\n]/).map((word) => word.trim().replace(/\s+/g, " ").slice(0, 24)).filter(Boolean))];

/** What the form begins with after a post was pasted. What the post does not say stays as it was typed. */
export function fromPasted(read: Pasted, typed: ListingValues): ListingValues {
  const amharic = /[\u1200-\u135a]/.test(`${read.title} ${read.description}`);
  const words = read.description || read.title;
  const sizes = sizesRead(read.sizes, read.colours);
  return {
    ...typed,
    selling: "carried",
    ...(read.title ? (amharic ? { title_am: read.title, title_en: "" } : { title_en: read.title, title_am: "" }) : {}),
    ...(words ? (amharic ? { description_am: words, description_en: "" } : { description_en: words, description_am: "" }) : {}),
    ...(read.category_id ? { category_id: read.category_id } : {}),
    ...(read.condition ? { condition: read.condition } : {}),
    ...(read.price_santim !== null ? { price: santimAsTyped(read.price_santim), unit: read.unit } : {}),
    ...(sizes ? { choices: JSON.stringify(sizes) } : {}),
  };
}

function sizesRead(sizes: string[], colours: string[]): Sizes | null {
  if (!sizes.length && !colours.length) return null;
  const kinds: Kind[] = [...(sizes.length ? (["size"] as const) : []), ...(colours.length ? (["colour"] as const) : [])];
  return { ...NO_SIZES, on: true, kinds, words: { size: sizes, colour: colours, own: [] } };
}

export const isOfSizes = (draft: Pick<Draft, "sizes" | "colours">) => draft.sizes.length > 0 || draft.colours.length > 0;

/** The words of the field, and of what a post can lack. */
export type PasteWords = Pick<Messages["posts"], "pasteTitle" | "pasteLead" | "pasteRead" | "pasteDone" | "pasteAsks" | "pasteLeft" | "m_price" | "m_prices" | "m_category" | "m_title" | "m_several" | "m_sold" | "m_colours">;
export const pasteWords = ({ pasteTitle, pasteLead, pasteRead, pasteDone, pasteAsks, pasteLeft, m_price, m_prices, m_category, m_title, m_several, m_sold, m_colours }: Messages["posts"]): PasteWords => ({ pasteTitle, pasteLead, pasteRead, pasteDone, pasteAsks, pasteLeft, m_price, m_prices, m_category, m_title, m_several, m_sold, m_colours });
