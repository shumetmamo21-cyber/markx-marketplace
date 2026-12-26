// A one-time link to a page of MarkX: those that MarkX emails,
// `/{language}/confirm-email#…`, `/{language}/reset-password#…` (D-122) and
// `/{language}/keep-telegram#…` (D-135), and an
// invitation to a team (D-127), `/{language}/invitation#…`, which whoever
// invites gives to the person, and a new authenticator for somebody of the staff who lost
// theirs (D-151), `/{language}/admin/new-authenticator#…`, and one delivery for its rider (D-161),
// `/{language}/rider#…`. What stands after the "#" is never sent to
// a server with the page. As soon as the page has read it, it takes it out of
// the address and keeps it in this tab's own storage: so it is not in a
// picture of the screen or in an address someone passes on, and it is still
// there after signing in, after changing the language and after loading the
// page again. It goes with the tab. What no page can prevent: the browser's own
// list of visited pages may keep the address the link was opened with, until
// the link is used or runs out.

export type EmailLinkKind = "confirm" | "reset" | "invitation" | "keep_telegram" | "authenticator" | "rider";

/** The browser's own things this needs; the tests give stand-ins. */
export type Tab = {
  location: Pick<Location, "hash" | "pathname" | "search">;
  history: Pick<History, "replaceState">;
  sessionStorage: Pick<Storage, "getItem" | "setItem" | "removeItem">;
};

const KEYS: Record<EmailLinkKind, string> = { confirm: "markx.confirm-email", reset: "markx.reset-password", invitation: "markx.invitation", keep_telegram: "markx.keep-telegram", authenticator: "markx.new-authenticator", rider: "markx.rider" };

// 64 letters and digits (markx/accounts/email_links.py, `_new_token`, and
// markx/teams/service.py, `make`). Whatever a mail program added behind them
// is left off; another "#…" (the link that skips to the page's content) is not
// one.
const TOKEN = /^#?([0-9a-f]{64})(?![0-9a-z])/i;

function tokenIn(text: string | null): string | null {
  return TOKEN.exec(text ?? "")?.[1]?.toLowerCase() ?? null;
}

/** The link this page was opened with, or the one this tab still keeps. A
 * browser that refuses to keep anything still has it in the address. */
export function emailLink(tab: Tab, kind: EmailLinkKind): string | null {
  const opened = tokenIn(tab.location.hash);
  if (opened) return opened;
  try {
    return tokenIn(tab.sessionStorage.getItem(KEYS[kind]));
  } catch {
    return null;
  }
}

/** Keep the link in this tab and take it out of the address. Where the
 * browser keeps nothing, the address stays as it is. Without a link in the
 * address there is nothing to do: one that was forgotten meanwhile stays so. */
export function putAway(tab: Tab, kind: EmailLinkKind): void {
  const token = tokenIn(tab.location.hash);
  if (!token) return;
  try {
    tab.sessionStorage.setItem(KEYS[kind], token);
  } catch {
    return;
  }
  tab.history.replaceState(null, "", `${tab.location.pathname}${tab.location.search}`);
}

/** Another link was opened in this tab (`to`: the address it led to). On a slow phone
 * Next.js may write its own address back in the moment before the page hears of it, and the
 * link is gone from there (D-163): the browser still says where it led. */
export function keepOpened(tab: Tab, kind: EmailLinkKind, to: string): void {
  const at = to.indexOf("#");
  const token = at < 0 ? null : tokenIn(to.slice(at));
  if (!token || tokenIn(tab.location.hash)) return;
  try {
    tab.sessionStorage.setItem(KEYS[kind], token);
  } catch {
    // Nothing is kept here: the page stays with the link it has.
  }
}

/** Once the link was used, or can never work again. */
export function forgetLink(tab: Tab, kind: EmailLinkKind): void {
  try {
    tab.sessionStorage.removeItem(KEYS[kind]);
  } catch {
    // Nothing was kept.
  }
}
