import type { Locale } from "./i18n";

// The account page (D-124), organized like those of the big shops: a profile
// header, the orders, and a short list of places to go, each a part of the
// page on its own. The address says which part is open, so the server draws
// it, "back" works by itself, and nothing needs a script.

/** The parts that open on their own, in the founder's order. */
export const ACCOUNT_PARTS = ["profile", "addresses", "security", "messages", "language", "help"] as const;
export type AccountPart = (typeof ACCOUNT_PARTS)[number];

/** `menu`: the header, the orders and the list of parts, where the site's own
 * links lead. `all`: that with every part below it, the page's plain address,
 * which links from before D-124 and the browser journeys use. */
export type AccountView = "all" | "menu" | AccountPart;

/** What `?show=` asks for. A word it does not know opens the menu. */
export function accountView(show: string | string[] | undefined): AccountView {
  const asked = Array.isArray(show) ? show[0] : show;
  if (asked === undefined) return "all";
  return (ACCOUNT_PARTS as readonly string[]).includes(asked) ? (asked as AccountPart) : "menu";
}

export function accountHref(lang: Locale, view: AccountView): string {
  return view === "all" ? `/${lang}/account` : `/${lang}/account?show=${view}`;
}

/** Whether the page shows this part in this view. */
export function showsPart(view: AccountView, part: AccountPart): boolean {
  return view === "all" || view === part;
}

/** Whether the page shows the header, the orders and the list of parts. */
export function showsMenu(view: AccountView): boolean {
  return view === "all" || view === "menu";
}

/** Where someone who is not signed in goes, to come back to the same view. */
export function accountSignIn(lang: Locale, view: AccountView): string {
  const back = accountHref(lang, view);
  return `/${lang}/sign-in?next=${view === "all" ? back : encodeURIComponent(back)}`;
}

/** The first letter of a name, for the round picture beside it; none for a
 * name that is only digits, a phone number. */
export function initialOf(name: string | null | undefined): string {
  const first = [...(name ?? "").trim()].find((char) => /\p{L}/u.test(char));
  return first ? first.toLocaleUpperCase("en-US") : "";
}
