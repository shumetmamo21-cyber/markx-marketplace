/** The first word, after the language, of every address MarkX has a page for.
 * `pages.test.ts` keeps the list in step with the folders of `app/[lang]`. */
const PAGES = new Set([
  "account",
  "admin",
  "ask",
  "banned-items",
  "c",
  "cart",
  "categories",
  "checkout",
  "confirm-email",
  "deliver-to",
  "forgot-password",
  "google",
  "help",
  "hidden",
  "invitation", "keep-telegram", "delete-account",
  "lost-order",
  "order-emails",
  "orders",
  "p",
  "reading",
  "register",
  "reset-password",
  "rider",
  "reviews",
  "rules",
  "s",
  "search",
  "seller",
  "selling",
  "sign-in",
  "tg",
  "track",
]);

/** The proxy says with this header that it has answered "not found" itself. */
export const NOT_FOUND_HEADER = "x-markx-not-found";

/** Whether some page may be at `/am/<word>…`; the home page has no word. */
export function hasPage(word: string): boolean {
  return !word || PAGES.has(word);
}
