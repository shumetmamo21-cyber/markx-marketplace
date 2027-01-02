import { type CookieBase, cookieName, isSecure } from "./cookies";
import "server-only";

import { cookies, headers } from "next/headers";
import { cache } from "react";

import { found } from "./api/found";
import { serverApi } from "./api/server";
import type { components } from "./api/schema";
import { googleWorksIn } from "./google";
import { whyNot } from "./shops";

export type Me = components["schemas"]["MeOut"];

/** Asked once for a page: its frame, its title and its screen all want to know. */
const askMe = cache(async () => (await serverApi({ ofMe: true })).GET("/api/v1/me", {}));

// The cookies that make a visitor somebody (`accounts/deps.py`, `orders/router.py`). Without them
// nobody is signed in and no cart is there, and the API need not be asked for that (D-170).
const hasCookie = async (...names: CookieBase[]) => {
  const jar = await cookies();
  return names.some((name) => jar.has(cookieName(name, isSecure())));
};

/** The signed-in person, or null. The API decides; this only asks. */
export async function getMe(): Promise<Me | null> {
  if (!(await hasCookie("session"))) return null;
  const { data, response } = await askMe();
  return response.status === 401 || !data ? null : data;
}

/** Whether this person has hidden a shop or somebody's words (D-216): then what is the same for everybody is
 * not the same for them. A visitor's browser says it itself (`saying_no/router.py`). */
export async function hidesSomething(): Promise<boolean> {
  return (await hasCookie("hides")) || Boolean((await getMe())?.hides);
}

/** The same for a page that is only for someone signed in: null when the API
 * says that nobody is. An API that could not answer is a fault, with its own
 * page and "Try again" (D-100), and never sends a signed-in person away to
 * sign in once more. */
export async function getSignedIn(): Promise<Me | null> {
  if (!(await hasCookie("session"))) return null;
  const answer = await askMe();
  return answer.response.status === 401 ? null : found(answer);
}

/** The sign-in that this browser still carries has ended: on another phone, or by its time (D-203).
 * An API that could not answer says nothing of it. */
export async function hasEnded(): Promise<boolean> {
  if (!(await hasCookie("session"))) return false;
  try {
    return (await askMe()).response.status === 401;
  } catch {
    return false;
  }
}

/** Why a screen of a shop does not work for this person, or null when it
 * does, by what the API says of their shops. Such a screen asks first, so that
 * nobody fills in a form the API then refuses (D-124); the API checks every
 * call again. */
export async function shopRefuses(sellerId: string, capability: string, trading = false): Promise<ReturnType<typeof whyNot>> {
  return whyNot((await getMe())?.sellers ?? [], sellerId, capability, trading);
}

/** Whether Telegram opened this page (D-202), as its entry left it said. The page itself looks again
 * (`components/telegram/Inside.tsx`): a browser inside Telegram has the same cookies. */
export const isInside = () => hasCookie("in_tg");

/** Whether the page is open inside Telegram or in the app (D-204): nothing digital is for sale there. */
export const inAShell = () => hasCookie("in_tg", "shell");

/** Whether Google opens its page in this browser: not in the small ones inside other apps (D-205). */
export const googleOpens = async () => !(await isInside()) && googleWorksIn((await headers()).get("user-agent") ?? "");

export type InsideTelegram = components["schemas"]["TelegramAppOut"];

/** What MarkX knows of the Telegram in which this page is open, and whose links open it there. */
export const getInsideTelegram = cache(async (): Promise<InsideTelegram | null> => {
  try {
    return (await (await serverApi()).GET("/api/v1/telegram-app", {})).data ?? null;
  } catch {
    return null; // the page stands without it
  }
});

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
  return { email: false, telegram: false, google: false, sms: false, staff_phone_password: false, password_min_length: 0 };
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
  if (!(await hasCookie("session", "cart"))) return 0;
  const api = await serverApi();
  try {
    const { data } = await api.GET("/api/v1/cart/count", {});
    return data?.items ?? 0;
  } catch {
    return 0;
  }
}
