// What a page sends along of MarkX's words for the search in the list of places, and for where one
// product goes (D-180): only their own, because these pages are nearly full (D-084).
import type { Messages } from "./i18n";

const FINDER = ["field", "townField", "hint", "loading", "failed", "again", "found", "none", "notThere", "region", "chooseRegion", "nearest", "name", "use", "pick", "change", "search"] as const satisfies readonly (keyof Messages["town"])[];
export type FinderWords = Pick<Messages["town"], (typeof FINDER)[number]>;

/** The words of the search in a form. */
export function finderWords(t: Messages["town"]): FinderWords {
  return Object.fromEntries(FINDER.map((word) => [word, t[word]])) as FinderWords;
}

const SEND_TOO = ["askTitle", "askTitleOne", "askLead", "askAll", "askOne", "askChoose", "askNone", "askThese", "askedSent", "askedOne", "askedNone"] as const satisfies readonly (keyof Messages["sending"])[];
export type SendTooWords = Pick<Messages["sending"], (typeof SEND_TOO)[number]>;

/** The words of `SendThemToo`. */
export function sendTooWords(t: Messages["sending"]): SendTooWords {
  return Object.fromEntries(SEND_TOO.map((word) => [word, t[word]])) as SendTooWords;
}

const GOES = ["pickUpOnly", "sayWhere", "collection", "riderInTown", "courierInTown", "keepHere", "goesAll", "goesHere", "goesNowhere", "change", "changed"] as const satisfies readonly (keyof Messages["sending"])[];
export type GoesWords = Pick<Messages["sending"], (typeof GOES)[number]>;

/** The words of `OfferDelivery`, and of the box around it. */
export function goesWords(t: Messages["sending"]): GoesWords {
  return Object.fromEntries(GOES.map((word) => [word, t[word]])) as GoesWords;
}
