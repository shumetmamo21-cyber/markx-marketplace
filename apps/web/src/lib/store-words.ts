import type { Messages } from "./i18n";

/** Of the words of the whole seller centre, which are 7.5 KB, what the shop's settings say: that page is nearly
 * full (page weight, D-211). */
const SAID = [
  "contactPhone", "contactPhoneHint", "save", "saved", "storeAreas", "storeDescription", "storeLink", "storeName", "storeReturns", "storeSlugHint", "storeTelegram",
  "logoChoose", "logoLead", "logoNone", "logoRemove", "logoRemoved", "logoSaved", "logoTitle", "logoUpload",
] as const satisfies readonly (keyof Messages["seller"])[];
export type StoreWords = Pick<Messages["seller"], (typeof SAID)[number]>;

export const storeWords = ({ seller }: Pick<Messages, "seller">) => Object.fromEntries(SAID.map((key) => [key, seller[key]])) as StoreWords;
