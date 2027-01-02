import { fill, type Messages } from "./i18n";
import { deliveryLabel } from "./labels";
import type { StepState } from "./order-progress";

// Checkout's four steps and its running total (D-124), for a signed-in buyer
// and for a guest alike. The server prices the order (G.5): what stands here
// is added up from its own amounts, and the review shows its own total.

export type CheckoutStepId = "address" | "delivery" | "payment" | "review";

/** Which steps are done. `ready`: the address is known (or none is needed),
 * so each shop's delivery and the payment can be chosen; `reviewed`: the
 * server has priced the order and its total is on the page. */
export function checkoutSteps({ ready, reviewed }: { ready: boolean; reviewed: boolean }): { id: CheckoutStepId; state: StepState }[] {
  const chosen: StepState = reviewed ? "done" : ready ? "now" : "next";
  return [
    { id: "address", state: ready ? "done" : "now" },
    { id: "delivery", state: chosen },
    { id: "payment", state: chosen },
    { id: "review", state: ready && reviewed ? "now" : "next" },
  ];
}

/** The refusal of an area MarkX does not deliver to. */
export const NOT_SERVED = "address_not_served";

/** What stands where the delivery and the payment are chosen: the `choices`,
 * once checkout is `ready` for them; else why they are not there. The cart
 * could not be read (`failed`: the code of why); MarkX has switched off the
 * sub-city of the chosen address, so that nothing is on its way (`closed`);
 * the cart is still being read for that address (`reading`); or an `address`
 * is chosen first. */
export function checkoutStage({ ready, failed, cartRead, digital, addressId, zone }: { ready: boolean; failed: string; cartRead: boolean; digital: boolean; addressId: string; zone: string | undefined }): "choices" | "failed" | "closed" | "reading" | "address" {
  if (ready) return "choices";
  if (failed) return failed === NOT_SERVED ? "closed" : "failed";
  if (cartRead && !digital && addressId !== "" && zone === undefined) return "closed";
  return !cartRead || addressId !== "" ? "reading" : "address";
}

/** Refusals that say the cart, or what its shops offer, is not what the page
 * shows any more: changed in another tab, by a shop, or the last one sold. It
 * is read again, and the order reviewed again. */
const CHANGED = ["address_required", "buyer_note_required", "cart_empty", "cart_item_unavailable", "cart_mixes_digital", "cash_not_by_transport", "delivery_changed", "delivery_choice_missing", "delivery_choice_unknown", "delivery_method_unavailable", "digital_needs_account", "digital_payment_method", "out_of_stock", "price_changed", "total_changed"];
/** Those that only the cart puts right. */
const IN_THE_CART = ["buyer_note_required", "cart_item_unavailable", "cart_mixes_digital", "new_buyer_order_too_large", "order_too_large", "out_of_stock", "own_store", "price_changed", "shop_takes_none_from_you"];

export function cartChanged(code: string): boolean {
  return CHANGED.includes(code);
}

/** Refusals given before the API looks whether the same order was placed
 * already: one that was sent before may be there all the same. */
export function notLookedFor(code: string): boolean {
  return code === "not_authenticated" || code === "rate_limited";
}

/** What the API refused, in words (`other`: its own). `gone`: a shop's way
 * that was chosen and is not offered any more, and the one that stands chosen
 * now, which nobody chose. */
export function refusalWords(t: Pick<Messages, "checkout">, code: string, gone: { store: string; before: string; now: string } | undefined, other: string): string {
  const c = t.checkout;
  if (gone) return fill(c.wayGone, { store: gone.store, before: deliveryLabel(t, gone.before), now: deliveryLabel(t, gone.now) });
  return code === "delivery_changed" ? c.deliveryChanged : code === "total_changed" ? c.totalChanged : code === "price_changed" ? c.priceChanged : other;
}

/** Where a refused order is put right, when that is not on this page. */
export function wayOut(code: string): "cart" | "sign_in" | null {
  if (code === "not_authenticated") return "sign_in";
  return IN_THE_CART.includes(code) ? "cart" : null;
}

/** How each shop delivers, once its choices were read again: what was chosen
 * stays while the shop still offers it, else its first; `none` for a shop
 * that offers nothing. */
export function chosenAgain<Method extends string>(groups: readonly { store_slug: string; delivery_options?: readonly { method: string }[] | null }[], before: Readonly<Record<string, Method>>, none: Method): Record<string, Method> {
  return Object.fromEntries(groups.map((group) => {
    const offered = (group.delivery_options ?? []).map((option) => option.method as Method);
    const chosen = before[group.store_slug];
    return [group.store_slug, chosen && offered.includes(chosen) ? chosen : (offered[0] ?? none)];
  }));
}

type Group = { store_slug: string; items_total_santim: number; delivery_options?: readonly { method: string; fee_santim: number }[] | null };

/** What the order comes to with the delivery chosen for each shop. `delivery`
 * and `total` are null while a shop has no delivery chosen that it offers. */
export function totalsSoFar(groups: readonly Group[], chosen: Readonly<Record<string, string>>): { items: number; delivery: number | null; total: number | null } {
  const items = groups.reduce((sum, group) => sum + group.items_total_santim, 0);
  let delivery = 0;
  for (const group of groups) {
    const option = group.delivery_options?.find((one) => one.method === chosen[group.store_slug]);
    if (!option) return { items, delivery: null, total: null };
    delivery += option.fee_santim;
  }
  return { items, delivery, total: items + delivery };
}

// What the two checkouts say about digital items (D-115). Most of those words
// are for the shop and for the download: sent along they were 2 KB of a page
// that has the least to spare (D-084, D-128).
const DIGITAL = {
  guest: ["cartMixed", "guestTitle", "guestLead", "signIn"],
  buyer: ["cartMixed", "checkoutNoAddress", "checkoutStep1", "next", "payNote"],
} as const satisfies Record<string, readonly (keyof Messages["digital"])[]>;
export type DigitalWords<Who extends keyof typeof DIGITAL> = Pick<Messages["digital"], (typeof DIGITAL)[Who][number]>;

export function digitalWords<Who extends keyof typeof DIGITAL>(who: Who, d: Messages["digital"]): DigitalWords<Who> {
  return Object.fromEntries(DIGITAL[who].map((word) => [word, d[word]])) as DigitalWords<Who>;
}
