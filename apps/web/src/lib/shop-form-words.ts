// What the two forms that ask in which town a shop stands send along of the seller centre's words: only
// their own, because these pages are nearly full (page weight, D-084, D-180).
import type { Messages } from "./i18n";
import type { FinderWords } from "./place-words";

const pick = <T extends object, K extends keyof T>(from: T, keys: readonly K[]) => Object.fromEntries(keys.map((key) => [key, from[key]])) as Pick<T, K>;

const BOTH = ["contactPhone", "legalName", "licence", "saved", "shopAddress", "shopTown", "tin", "tradeName"] as const satisfies readonly (keyof Messages["seller"])[];
const APPLICATION = [...BOTH, "applySend", "kind", "storeSlug", "storeSlugHint"] as const satisfies readonly (keyof Messages["seller"])[];
const LEGAL = [...BOTH, "contactPhoneHint", "latitude", "locationFailed", "locationHint", "locationTitle", "longitude", "save", "useLocation"] as const satisfies readonly (keyof Messages["seller"])[];

type Around = Pick<Messages, "apiErrors"> & { applying: Pick<Messages["applying"], "kept">; town: FinderWords };
export type ApplicationWords = Around & { seller: Pick<Messages["seller"], (typeof APPLICATION)[number]> };
export type LegalWords = Around & { seller: Pick<Messages["seller"], (typeof LEGAL)[number]> };

export const applicationSellerWords = (t: Messages): ApplicationWords["seller"] => pick(t.seller, APPLICATION);
/** Also those of the form for the shop's phone alone, which stands there once the rest is locked. */
export const legalSellerWords = (t: Messages): LegalWords["seller"] => pick(t.seller, LEGAL);
