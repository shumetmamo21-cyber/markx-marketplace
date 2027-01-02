import type { Messages } from "@/lib/i18n";
import { BOX, CHART, CLOCK, HELP, HOME, LEAVE, MONEY, PAPER, PEOPLE, PERSON, RECEIPT, SEARCH, SHIELD, SHOP, SLIDERS, STAR, TAG, TRUCK, WALLET } from "@/lib/icons";

/** `icon`: one of the site's own icons (`lib/icons.ts`, D-124). */
export type MenuItem = { href: string; label: string; icon: string; primary: boolean };

/** The screens a shop member may open (blueprint I.4), work first. Each is
 * shown only to a role holding its capability (C.3), as /me sends them; the
 * API checks the same capability again on every call (require_seller). The
 * overview is every member's; `primary` items also sit in the phone's
 * bottom bar, the rest are reached from the overview. */
export function sellerMenu(
  lang: string,
  sellerId: string,
  membership: { capabilities: readonly string[]; store_slug: string | null; status?: string },
  t: Pick<Messages, "seller" | "digitalPay" | "hours" | "questions" | "sending" | "posts" | "refusing">,
): MenuItem[] {
  const can = new Set(membership.capabilities);
  const s = t.seller;
  const base = `/${lang}/seller/${sellerId}`;
  const items: [string | null, string, string, string, boolean][] = [
    [null, "", s.navHome, HOME, true],
    ["handle_orders", "/orders", s.navOrders, RECEIPT, true],
    // What buyers ask before they order (D-172).
    ["handle_orders", "/questions", t.questions.shopTitle, HELP, false],
    ["manage_offers", "/offers", s.navOffers, TAG, true],
    // A shop's own listings of anything legal (D-114).
    ["manage_offers", "/listings", s.navListings, BOX, false],
    // Posts of its own channel on their way to becoming products (D-210).
    ["manage_offers", "/posts", t.posts.nav, PAPER, false],
    // What buyers asked for and MarkX does not have (D-140).
    ["manage_offers", "/wishes", s.navWishes, SEARCH, false],
    ["reply_to_reviews", "/reviews", s.navReviews, STAR, true],
    ["see_buyer_contact", "/customers", s.navCustomers, PEOPLE, false],
    ["see_performance", "/performance", s.navPerformance, CHART, false],
    // MarkX's monthly fee bills (D-116): the owner and finance.
    ["see_statements", "/bills", s.navBills, MONEY, false],
    ["edit_store", "/store", s.navStoreSettings, SLIDERS, false],
    // From when to when it is open, and "We are away" (D-171).
    ["edit_store", "/hours", t.hours.menu, CLOCK, false],
    // Where it sends, who carries it, the price and the days (D-180).
    ["edit_store", "/delivery", t.sending.title, TRUCK, false],
    // From whom it takes no orders, and only orders with a confirmed number (D-216).
    ["edit_store", "/refused", t.refusing.nav, SHIELD, false],
    ["manage_staff", "/team", s.navTeam, PERSON, false],
    ["change_legal_details", "/documents", s.navDocuments, PAPER, false],
    ["change_legal_details", "/legal", s.navLegal, SHIELD, false],
    // Where the buyers of digital items pay the shop (D-132): its owner.
    ["change_payout_account", "/buyers-pay", t.digitalPay.navLabel, MONEY, false],
    ["change_payout_account", "/payout", s.navPayout, WALLET, false],
  ];
  return [
    ...items
      .filter(([capability]) => capability === null || can.has(capability))
      .map(([, path, label, icon, primary]) => ({ href: `${base}${path}`, label, icon, primary })),
    // Buyers see a shop's own page only while it is active.
    ...(membership.store_slug && (membership.status ?? "active") === "active" ? [{ href: `/${lang}/s/${membership.store_slug}`, label: s.navStore, icon: SHOP, primary: false }] : []),
    { href: `/${lang}`, label: s.navExit, icon: LEAVE, primary: false },
  ];
}

/** Where the seller entry sends a member: the first piece of work their role
 * allows (orders, then offers, then reviews), or the overview. */
export function sellerLanding(items: MenuItem[], sellerId: string): string | undefined {
  const work = items.find((item) => item.primary && !item.href.endsWith(`/seller/${sellerId}`));
  return (work ?? items[0])?.href;
}
