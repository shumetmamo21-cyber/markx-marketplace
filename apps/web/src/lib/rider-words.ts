import type { UnitWords } from "./units";
import type { ErrorTexts, Messages } from "./i18n";
import { fill } from "./i18n";

/** The refusals that the rider's page can get (D-161); `rider.test.ts` holds the list to the
 * API's own code. Each page carries only its own words (page weight). */
export const RIDER_ERRORS = [
  "gate_photo_not_available", "handover_code_locked", "handover_code_wrong", "network_unavailable", "order_not_awaiting_handover", "photo_file_missing", "rate_limited",
  "rider_link_ended", "server_unavailable", "unknown", "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

export type RiderWords = { rider: Messages["rider"]; apiErrors: ErrorTexts["apiErrors"]; waits: string; units: UnitWords };

export function riderWords(t: Messages): RiderWords {
  return {
    rider: t.rider,
    apiErrors: Object.fromEntries(RIDER_ERRORS.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"],
    waits: t.email.askingLink,
    units: t.units,
  };
}

/** What passing the link on needs, on the shop's page and on the staff's (`errors`: the
 * refusals that page can get). */
export type PassOnWords = { riderLink: Messages["riderLink"]; apiErrors: ErrorTexts["apiErrors"] };
const LINK_ERRORS = ["conflict_of_interest", "conflict_own_order", "network_unavailable", "not_authenticated", "order_not_found", "order_not_on_its_way", "permission_denied", "rate_limited", "seller_closed", "seller_not_found", "seller_session_required", "server_unavailable", "unknown"] as const satisfies readonly (keyof Messages["apiErrors"])[];
export const passOnWords = (t: Messages): PassOnWords => ({
  riderLink: t.riderLink,
  apiErrors: Object.fromEntries(LINK_ERRORS.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"],
});

/** What the rider can choose when it did not work, as the API names it. */
export const RIDER_REASONS = ["rider_nobody_there", "rider_wrong_address", "rider_not_wanted", "rider_something_else"] as const;

/** The ways in which a phone passes the link on. Each opens the app itself: the link goes
 * through no website, and so into nobody's log. */
export function passOn(words: string, url: string, phone: string | null): { telegram: string; whatsapp: string; sms: string } {
  const all = `${words}\n${url}`;
  // An SMS is short and is paid by its length: the Amharic line alone.
  const short = `${words.split("\n")[0]}\n${url}`;
  return {
    telegram: `tg://msg_url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(words)}`,
    whatsapp: `whatsapp://send?${phone ? `phone=${phone.replace(/\D/g, "")}&` : ""}text=${encodeURIComponent(all)}`,
    // "?&" is read by Android and by the iPhone.
    sms: `sms:${phone ?? ""}?&body=${encodeURIComponent(short)}`,
  };
}

// Only MarkX's own link for a rider is ever passed on.
const LINK = /^https?:\/\/[^/?#\s]+\/am\/rider#[0-9a-f]{64}$/;
export const safeRiderLink = (url: string | null | undefined): string | null => (url && LINK.test(url) ? url : null);

/** How the buyer pays at the door, and to whom. */
export function payWords(r: Messages["rider"], shop: string, amount: string, method: string | null, way: string, reference: string): string {
  if (method === "cash") return fill(r.payCash, { amount, shop });
  return fill(method ? r.payShop : r.payAsk, { amount, shop, way, reference });
}
