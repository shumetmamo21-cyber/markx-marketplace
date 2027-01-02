import { addisDay } from "./format";

// The days that a shop may name on an order. In a file of their own: the page of an order has no room for the rest
// of what a new product needs (`listing.ts`, D-214).

/** As `listing.ts` has it; `listing.test.ts` holds the two together. */
export const MADE_TO_ORDER_MAX_DAYS = 90;

/** The days a shop may give as "ready by" when it confirms an order made to
 * order: from today in Addis Ababa to MADE_TO_ORDER_MAX_DAYS ahead, as the
 * date field's own limits. The API checks the same range. */
export function readyByBounds(now: Date = new Date()): { min: string; max: string } {
  return { min: addisDay(now), max: addisDay(new Date(now.getTime() + MADE_TO_ORDER_MAX_DAYS * 86_400_000)) };
}

/** The days on which goods for another town may arrive (D-180): from today to 30 days ahead. The API
 * checks the same. */
export function arrivalBounds(now: Date = new Date()): { min: string; max: string } {
  return { min: addisDay(now), max: addisDay(new Date(now.getTime() + 30 * 86_400_000)) };
}
