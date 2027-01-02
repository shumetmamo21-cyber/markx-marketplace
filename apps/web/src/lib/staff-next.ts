import { safeNext } from "./safe-next";

/** The pages of the staff area by the first word after `/admin/`, but for its sign-in.
 * `staff-next.test.ts` keeps the list in step with the folders of `admin/(desk)`. */
export const STAFF_PAGES = new Set([
  "accounts", "amharic", "asked-for", "audit", "before-customers", "bills", "catalog", "channels", "dashboard", "data-requests", "delivery", "dispatch", "exports",
  "fees", "for-shops", "invitations", "listings", "more", "my-sign-in", "ops", "orders", "pictures", "places", "problems", "products", "questions", "reports", "reviews", "rules",
  "search", "sellers", "settings", "setup", "shops-to-call", "shut-out", "staff", "without-sale",
]);

/** The proxy says with this header which page of the staff area was asked for: a page's
 * frame cannot see its own address. */
export const STAFF_PLACE_HEADER = "x-markx-staff-place";

/** Where staff go after signing in (D-150): the page of the staff area that a button in
 * Telegram or an email led to; anything else is "Today". */
export function staffNext(value: string | string[] | undefined | null, lang: string): string {
  const today = `/${lang}/admin`;
  const next = safeNext(value, today);
  const page = /^\/(?:am|en)\/admin\/([a-z-]+)(?:\/[A-Za-z0-9-]+)*(?:[?#].*)?$/.exec(next)?.[1];
  return page && STAFF_PAGES.has(page) ? next : today;
}

/** The staff's sign-in, which leads on to `next`. */
export function staffSignIn(next: string, lang: string): string {
  const signIn = `/${lang}/admin/sign-in`;
  return next === `/${lang}/admin` ? signIn : `${signIn}?next=${encodeURIComponent(next)}`;
}
