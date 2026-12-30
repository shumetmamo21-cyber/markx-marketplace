// Guest checkout (C-07, D-108): the pure parts of the guest's page, tested
// in guest-checkout.test.ts. Every rule is the API's: the page only shows
// what it allows and sends the guest's choices.

import { type ErrorTexts, apiErrorText, type Locale, type Messages } from "./i18n";
import type { Place } from "./place";

/** A refusal in words for the guest's page: the guest checkout's own words
 * first (kept in its own section, so no other page carries them, D-107's
 * page weight), then the words every page shares. Never the raw code. */
export function guestErrorText(t: ErrorTexts & { guest: Pick<Messages["guest"], "errors"> }, code: string): string {
  const own: Record<string, string> = t.guest.errors;
  return own[code] ?? apiErrorText(t, code);
}

const API_TRACK = "/api/v1/track/";

/** The order page on this site for the API's tracking link. The API's path
 * is the only input: anything else is refused, never followed. */
export function trackPageHref(trackingPath: string, lang: Locale): string | null {
  if (!trackingPath.startsWith(API_TRACK)) return null;
  const rest = trackingPath.slice(API_TRACK.length);
  // An order id, then the signed query; nothing that could leave the site.
  if (!/^[0-9a-f-]{36}\?expires=\d+&signature=[A-Za-z0-9_-]{20,64}$/.test(rest)) return null;
  return `/${lang}/track/${rest}`;
}

/** The same link as "Keep your order" needs it (D-167). */
export function orderLink(href: string, code: string) {
  const { pathname, searchParams } = new URL(href, "https://markx.invalid");
  return { id: pathname.split("/").at(-1)!, expires: Number(searchParams.get("expires")), signature: searchParams.get("signature") ?? "", href, code };
}

/** The ways a guest may receive one shop's part: delivered to the door, and
 * collected at the shop only while operations allow it (the founder's
 * decision of 24 November 2026: a guest pays at the door). */
export function guestDeliveryOptions<T extends { method: string }>(
  options: readonly T[] | null | undefined,
  collectionAllowed: boolean,
): T[] {
  return (options ?? []).filter((option) => collectionAllowed || option.method !== "shop_collection");
}

export type GuestForm = {
  recipient: string;
  phone: string;
  area: string;
  landmark: string;
  notes: string;
  /** For when the first number is off (C-08, D-180). */
  phone2?: string;
  /** The name of a town that is not on the list, as it was typed (D-180). */
  town?: string;
  /** The point on the map, taken with a press (D-164). */
  place?: Place | null;
};

/** The guest's details as the API reads them (`GuestDetailsIn`): trimmed,
 * and the rider's notes left out when empty. The API checks every field.
 * `pickUp`: only who picks everything up (D-187), whatever was typed of a place. */
export function guestDetails(form: GuestForm, pickUp = false) {
  if (pickUp) return { recipient_name: form.recipient.trim(), phone: form.phone.trim() };
  const notes = form.notes.trim();
  const phone2 = form.phone2?.trim();
  return {
    recipient_name: form.recipient.trim(),
    phone: form.phone.trim(),
    delivery_area_id: form.area,
    landmark: form.landmark.trim(),
    driver_notes: notes || null,
    ...(phone2 ? { phone2 } : {}),
    ...(form.town ? { place_name: form.town } : {}),
    ...form.place,
  };
}
