// What each row of a shop's offers, and the form for a new listing, send along of MarkX's words: only
// their own. The words of the whole seller centre are 7.5 KB, and these pages are nearly full (page
// weight, D-084, D-180).
import type { Messages } from "./i18n";
import { goesWords, type GoesWords } from "./place-words";
import type { UnitWords } from "./units";

const SELLER = [
  "lowStock", "most", "mostHint", "mostNow", "navOrders", "needsConfirmation", "offerNowLive", "offerNowPaused", "offer_active", "offer_paused", "offer_removed", "offer_stale", "pause", "photosLink", "price", "resume", "save", "saved", "soldOut", "stockAway", "stockInShop", "stockKept", "stockKeptOrder", "stockNumbers", "typedNotSaved",
] as const satisfies readonly (keyof Messages["seller"])[];
const DIGITAL = ["badge_file", "badge_key", "badge_link"] as const satisfies readonly (keyof Messages["digital"])[];

export type OfferRowWords = Pick<Messages, "condition" | "apiErrors" | "sizes"> & {
  seller: Pick<Messages["seller"], (typeof SELLER)[number]>;
  digital: Pick<Messages["digital"], (typeof DIGITAL)[number]>;
  sending: GoesWords;
  units: UnitWords;
};

const pick = <T extends object, K extends keyof T>(from: T, keys: readonly K[]) => Object.fromEntries(keys.map((key) => [key, from[key]])) as Pick<T, K>;

export const offerRowWords = (t: Messages): OfferRowWords => ({
  seller: pick(t.seller, SELLER), digital: pick(t.digital, DIGITAL), sending: goesWords(t.sending), condition: t.condition, apiErrors: t.apiErrors, sizes: t.sizes, units: t.units,
});

const LISTING = [
  "carried", "digital", "digitalLead", "file", "how0", "how1", "how2", "how3", "how4", "howTitle", "kind", "kind_file", "kind_fileHint", "kind_key", "kind_keyHint", "kind_link", "kind_linkHint", "link", "software", "stepGets", "stepPrice", "uploading", "whatSelling",
] as const satisfies readonly (keyof Messages["digital"])[];
export type ListingDigitalWords = Pick<Messages["digital"], (typeof LISTING)[number]>;
export const listingDigitalWords = (digital: Messages["digital"]): ListingDigitalWords => pick(digital, LISTING);
