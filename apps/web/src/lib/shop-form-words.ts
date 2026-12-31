// What the two forms that ask in which town a shop stands, the one for its payout account and the one that
// closes it send along of the seller centre's words: only their own, because these pages are nearly full
// (page weight, D-084, D-180).
import type { Messages } from "./i18n";
import type { FinderWords } from "./place-words";

const pick = <T extends object, K extends keyof T>(from: T, keys: readonly K[]) => Object.fromEntries(keys.map((key) => [key, from[key]])) as Pick<T, K>;

const BOTH = ["contactPhone", "legalName", "licence", "saved", "shopAddress", "shopTown", "tin", "tradeName"] as const satisfies readonly (keyof Messages["seller"])[];
const APPLICATION = [...BOTH, "applySend", "kind", "storeSlug", "storeSlugMade"] as const satisfies readonly (keyof Messages["seller"])[];
const LEGAL = [...BOTH, "contactPhoneHint", "latitude", "locationFailed", "locationHint", "locationTitle", "longitude", "save", "useLocation"] as const satisfies readonly (keyof Messages["seller"])[];

type Around = Pick<Messages, "apiErrors"> & { applying: Pick<Messages["applying"], "kept">; town: FinderWords };
export type ApplicationWords = Around & { seller: Pick<Messages["seller"], (typeof APPLICATION)[number]> };
export type LegalWords = Around & { seller: Pick<Messages["seller"], (typeof LEGAL)[number]> };

export const applicationSellerWords = (t: Messages): ApplicationWords["seller"] => pick(t.seller, APPLICATION);
/** Also those of the form for the shop's phone alone, which stands there once the rest is locked. */
export const legalSellerWords = (t: Messages): LegalWords["seller"] => pick(t.seller, LEGAL);

const CLOSE = ["closeAllOrders", "closeConfirm", "closeLead", "closeOpen", "closeSend", "saved"] as const satisfies readonly (keyof Messages["seller"])[];
const PAYOUT = ["payoutAccountName", "payoutAccountNumber", "payoutKind", "payoutProvider", "payoutSave", "saved"] as const satisfies readonly (keyof Messages["seller"])[];
export type CloseWords = Pick<Messages["seller"], (typeof CLOSE)[number]>;
export type PayoutWords = Pick<Messages["seller"], (typeof PAYOUT)[number]>;

/** The boxes of an application: the account's own form, and the button that sends it all. */
const BOXES = [...PAYOUT, "payoutEnding", "payoutTitle", "submit", "submitWaits", "submitted"] as const satisfies readonly (keyof Messages["seller"])[];
export type BoxesWords = Pick<Messages["seller"], (typeof BOXES)[number]>;
export const boxesSellerWords = (t: Messages): BoxesWords => pick(t.seller, BOXES);

export const closeSellerWords = (t: Messages): CloseWords => pick(t.seller, CLOSE);
export const payoutSellerWords = (t: Messages): PayoutWords => pick(t.seller, PAYOUT);
