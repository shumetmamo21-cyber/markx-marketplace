// What a phone keeps by itself for MarkX (D-203), by its names. The worker (`worker.ts`), the pages and
// what runs when the network is gone (`gone.ts`) say the same.

/** The codes for the door of the orders of whoever is signed in: gone after signing out. */
export const MINE_KEY = "markx-mine";
/** Those of orders without an account, which their own links open. */
export const KEPT_KEY = "markx-kept";
/** That the icon for the home screen was offered. */
export const HOME_KEY = "markx_home";
/** So long an order without an account may stand here. Its link ends then as well. */
export const KEPT_CODES_DAYS = 60;

/** One order, as it can be seen without a network: only what somebody needs at the door. */
export type KeptOrder = {
  lang: "am" | "en";
  code: string;
  /** When it was read; and the same in words, as every page writes a time. */
  at: number;
  when: string;
  parts: { shop: string; status: string; code: string }[];
};
