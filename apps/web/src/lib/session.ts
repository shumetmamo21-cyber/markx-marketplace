import "server-only";

import { serverApi } from "./api/server";
import type { components } from "./api/schema";

export type Me = components["schemas"]["MeOut"];

/** The signed-in person, or null. The API decides; this only asks. */
export async function getMe(): Promise<Me | null> {
  const api = await serverApi();
  const { data, response } = await api.GET("/api/v1/me", {});
  if (response.status === 401 || !data) return null;
  return data;
}

export type SignInMethods = components["schemas"]["SignInMethodsOut"];

/** Which ways of signing in the server offers (D-101). When the API cannot
 * be asked, none: the page says signing in is unavailable, and offers no
 * button that would fail. */
export async function getSignInMethods(): Promise<SignInMethods> {
  const api = await serverApi();
  try {
    const { data } = await api.GET("/api/v1/auth/methods", {});
    if (data) return data;
  } catch {
    // The API is unreachable: the error page and "try again" are for pages
    // that need data; a sign-in page still renders and says so.
  }
  return { email: false, telegram: false, sms: false, staff_phone_password: false, password_min_length: 0 };
}

export type EmailOffer = components["schemas"]["EmailOfferOut"];

/** Whether this server sends email, and how long its links work (D-122). When
 * the API cannot be asked, it does not: no form is offered that would fail. */
export async function getEmailOffer(): Promise<EmailOffer> {
  const api = await serverApi();
  try {
    const { data } = await api.GET("/api/v1/auth/email", {});
    if (data) return data;
  } catch {
    // The API is unreachable; the page offers the other ways only.
  }
  return { on: false, reset_minutes: 0, confirm_hours: 0 };
}

export type GuestCheckoutTerms = components["schemas"]["GuestCheckoutTermsOut"];

/** What ordering as a guest offers today (C-07, D-108). When the API cannot
 * be asked, guest checkout is off: no form is offered that would fail. */
export async function getGuestCheckoutTerms(): Promise<GuestCheckoutTerms> {
  const api = await serverApi();
  try {
    const { data } = await api.GET("/api/v1/checkout/guest/terms", {});
    if (data) return data;
  } catch {
    // The API is unreachable; the page says guest checkout is unavailable.
  }
  return { enabled: false, max_order_value_santim: 0, shop_collection: false };
}

/** How many items the visitor's cart holds, for the header (D-123). Without
 * an answer the header simply shows no number: no page waits for it or fails
 * over it. */
export async function getCartCount(): Promise<number> {
  const api = await serverApi();
  try {
    const { data } = await api.GET("/api/v1/cart/count", {});
    return data?.items ?? 0;
  } catch {
    return 0;
  }
}
