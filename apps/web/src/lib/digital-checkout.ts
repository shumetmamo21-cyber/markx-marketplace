import type { components } from "./api/schema";

type Payment = components["schemas"]["PaymentRecordIn"]["method"];

// What both checkouts know of digital items (D-115). In a file of its own: the rest of `digital.ts` is
// for the shop and the download, and both checkouts are nearly full (D-084).

/** A digital item is paid to the shop before it is released, so never in
 * cash at a door (PROVISIONAL P-115-5). */
export const DIGITAL_PAYMENTS: readonly Payment[] = ["telebirr", "bank_transfer", "ethqr"];

/** Whether checkout can show its delivery, payment and review steps with
 * the cart it has read. A digital cart can at once: nothing is carried, so
 * it needs no address (which is why the cart is read before one is chosen).
 * Any other cart needs a chosen address and must have been read for that
 * address's zone, so its delivery choices and fees are the zone's own: until
 * then, a quick tap cannot review the order with another zone's choices. */
export function checkoutReady(state: {
  cart: { is_digital?: boolean | null } | null;
  addressId: string;
  zone: string | undefined;
  readForZone: string | undefined;
}): boolean {
  if (!state.cart) return false;
  if (state.cart.is_digital) return true;
  return Boolean(state.addressId) && state.zone !== undefined && state.readForZone === state.zone;
}
