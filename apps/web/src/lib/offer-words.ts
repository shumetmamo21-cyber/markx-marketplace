// What each row of a shop's offers sends along of MarkX's words: only its own. The words of the whole
// seller centre are 7.5 KB, and this page is nearly full (page weight, D-084, D-180).
import type { Messages } from "./i18n";
import { goesWords, type GoesWords } from "./place-words";

const SELLER = [
  "held", "lowStock", "needsConfirmation", "offerNowLive", "offerNowPaused", "offer_active", "offer_paused", "offer_removed", "offer_stale", "pause", "photosLink", "price", "resume", "save", "saved", "stock", "typedNotSaved",
] as const satisfies readonly (keyof Messages["seller"])[];
const DIGITAL = ["badge_file", "badge_key", "badge_link"] as const satisfies readonly (keyof Messages["digital"])[];

export type OfferRowWords = Pick<Messages, "condition" | "apiErrors"> & {
  seller: Pick<Messages["seller"], (typeof SELLER)[number]>;
  digital: Pick<Messages["digital"], (typeof DIGITAL)[number]>;
  sending: GoesWords;
};

const pick = <T extends object, K extends keyof T>(from: T, keys: readonly K[]) => Object.fromEntries(keys.map((key) => [key, from[key]])) as Pick<T, K>;

export const offerRowWords = (t: Messages): OfferRowWords => ({
  seller: pick(t.seller, SELLER), digital: pick(t.digital, DIGITAL), sending: goesWords(t.sending), condition: t.condition, apiErrors: t.apiErrors,
});
