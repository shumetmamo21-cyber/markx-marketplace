// What a phone keeps by itself for MarkX (D-203), by its names. The worker (`worker.ts`), the pages and
// what runs when the network is gone (`gone.ts`) say the same.

/** The codes for the door of the orders of whoever is signed in: gone after signing out. */
export const MINE_KEY = "markx-mine";
/** Those of orders without an account, which their own links open. */
export const KEPT_KEY = "markx-kept";
/** That the icon for the home screen was offered. */
export const HOME_KEY = "markx_home";
/** So long an order without an account may stand here at the very most. Its link ends then as well. */
export const KEPT_CODES_DAYS = 60;

/** PROVISIONAL (P-211-1): so many days after the goods should have arrived its code goes in any case. */
export const KEPT_AFTER_ARRIVAL_DAYS = 7;
/** PROVISIONAL (P-211-1): where nobody has said a day, they should arrive within so many days of the order. */
export const ARRIVES_WITHIN_DAYS = 14;

/** One order, as it can be seen without a network: only what somebody needs at the door. */
export type KeptOrder = {
  lang: "am" | "en";
  code: string;
  /** When it was read; and the same in words, as every page writes a time. */
  at: number;
  when: string;
  /** Until when it is kept at the latest (of an order without an account, D-211). */
  until?: number;
  /** When it was last asked whether the order goes on. */
  looked?: number;
  parts: { shop: string; status: string; code: string }[];
};
