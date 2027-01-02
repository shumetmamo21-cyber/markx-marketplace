import type { Messages } from "@/lib/i18n";
import { BELL, BOX, CART, CHART, CHECK, CLOCK, GRID, HELP, HOME, LOCK, MONEY, PAPER, PEOPLE, PENCIL, PERSON, PIN, RECEIPT, SEARCH, SHARE, SHIELD, SHOP, SLIDERS, STAR, TAG, TRUCK, WALLET } from "@/lib/icons";

/** `icon`: one of the site's own (`lib/icons.ts`). */
export type MenuItem = { href: string; label: string; icon: string };
export type MenuGroup = { key: GroupKey; title: string; items: MenuItem[] };
type GroupKey = "orders" | "shops" | "products" | "money" | "people" | "site";

/** Every page a staff role may open, in groups with plain names (D-148), the work first.
 * Each item is shown only to a role that holds its capability, or one of them (C.4); the
 * API checks the same capability again on every call. */
export function adminGroups(lang: string, capabilities: readonly string[], t: Pick<Messages, "admin" | "staffMenu" | "launch" | "places" | "channels" | "forShops" | "refusing">): MenuGroup[] {
  const can = new Set(capabilities);
  const a = t.admin;
  const groups: [GroupKey, [string | string[], string, string, string][]][] = [
    ["orders", [
      ["handle_cases", "problems", a.navProblems, BELL],
      ["find_orders", "orders", a.navOrders, RECEIPT],
      ["intervene_in_orders", "dispatch", a.navDispatch, TRUCK],
      // Orders that ended without a sale (D-134).
      ["handle_cases", "without-sale", a.navWithoutSale, CART],
    ]],
    ["shops", [
      ["review_sellers", "sellers", a.navSellers, SHOP],
      // The link, the QR code and the words for shop owners (D-211).
      ["review_sellers", "for-shops", t.forShops.title, SHARE],
      ["review_sellers", "invitations", a.navInvitations, PAPER],
      // Shops whose products nobody confirmed the price of (D-139).
      ["handle_cases", "shops-to-call", a.navToCall, CLOCK],
    ]],
    ["products", [
      ["curate_catalogue", "products", a.navProducts, BOX],
      ["curate_catalogue", "catalog", a.navCatalog, CHECK],
      ["moderate_listings", "listings", a.navListings, TAG],
      // Two shops with posts of one Telegram channel (D-210).
      ["moderate_listings", "channels", t.channels.title, SHIELD],
      ["moderate_listings", "pictures", a.navPictures, GRID],
      // What a search did not find, and somebody asked for (D-140).
      [["handle_cases", "curate_catalogue"], "asked-for", a.navAsked, HELP],
      ["moderate_reviews", "reviews", a.navReviews, STAR],
      // What buyers asked shops, and the answers (D-172).
      ["moderate_reviews", "questions", a.navQuestions, HELP],
      ["moderate_reviews", "reports", a.navReports, SHIELD],
      ["curate_catalogue", "setup", a.navSetup, PENCIL],
    ]],
    ["money", [
      // MarkX's fee and the shops' monthly bills (D-116).
      ["approve_money", "bills", a.navBills, WALLET],
      ["change_fees", "fees", a.navFees, MONEY],
      ["export_data", "exports", a.navExports, SHARE],
    ]],
    ["people", [
      // Account recovery for someone without Telegram (D-119).
      ["handle_cases", "accounts", a.navAccounts, LOCK],
      // Buyers whom several shops have shut out, and shops that shut out many (D-216).
      ["handle_cases", "shut-out", t.refusing.staffTitle, SHIELD],
      // People who ask about their data (D-134).
      ["handle_cases", "data-requests", a.navDataRequests, PERSON],
      ["manage_staff_and_settings", "staff", a.navStaff, PEOPLE],
    ]],
    ["site", [
      // The twelve marks before real customers (D-162).
      ["manage_staff_and_settings", "before-customers", t.launch.title, CHECK],
      ["find_orders", "dashboard", a.navDashboard, CHART],
      ["find_orders", "ops", a.navOps, BELL],
      ["tune_search", "search", a.navSearch, SEARCH],
      // The super administrator changes any setting; operations the risk limits.
      // The regions and towns of Ethiopia (D-180), and what MarkX asks in Addis Ababa.
      ["change_delivery_and_risk", "places", t.places.title, PIN],
      ["change_delivery_and_risk", "delivery", a.navDelivery, TRUCK],
      [["manage_staff_and_settings", "change_delivery_and_risk"], "settings", a.navSettings, SLIDERS],
      ["read_audit_log", "audit", a.navAudit, PAPER],
      // MarkX's own rules (D-153): every role reads the drafts.
      [["find_orders", "curate_catalogue"], "rules", a.navRules, SHIELD],
      // Every Amharic text, for somebody whose mother tongue it is (D-157): every role reads.
      [["find_orders", "curate_catalogue"], "amharic", a.navReading, PENCIL],
    ]],
  ];
  return groups
    .map(([key, items]) => ({
      key,
      title: t.staffMenu[`group_${key}`],
      items: items
        .filter(([capability]) => (Array.isArray(capability) ? capability : [capability]).some((c) => can.has(c)))
        .map(([, path, label, icon]) => ({ href: `/${lang}/admin/${path}`, label, icon })),
    }))
    .filter((group) => group.items.length);
}

/** The page of a group that the phone's bar opens, where the role may open it. */
const FIRST: Partial<Record<GroupKey, string>> = { orders: "orders", shops: "sellers", products: "products" };
const BAR = { orders: RECEIPT, shops: SHOP, products: BOX, money: WALLET } as const;

/** A member of staff's own password and authenticator (D-151): every role has it, so it
 * stands beside "Sign out" and in no group. */
export const mySignIn = (lang: string) => ({ href: `/${lang}/admin/my-sign-in`, icon: LOCK });

/** What stands at the bottom of a phone, as in the Seller centre: Today, three groups by a
 * short name, and "More" with all of them. `under`: the pages for which it is marked. */
export function adminBar(lang: string, groups: MenuGroup[], t: Pick<Messages, "staffMenu">): (MenuItem & { under: string[] })[] {
  const m = t.staffMenu;
  const home = `/${lang}/admin`;
  const shown = groups.filter((group): group is MenuGroup & { key: keyof typeof BAR } => group.key in BAR).slice(0, 3);
  const own = [mySignIn(lang).href]; // stands on "More", for every role
  const rest = groups.filter((group) => !shown.includes(group as (typeof shown)[number])).flatMap((group) => group.items.map((item) => item.href));
  return [
    { href: home, label: m.today, icon: HOME, under: [] },
    ...shown.map((group) => ({
      href: group.items.find((item) => item.href === `${home}/${FIRST[group.key]}`)?.href ?? group.items[0]!.href,
      label: m[`bar_${group.key}`], icon: BAR[group.key], under: group.items.map((item) => item.href),
    })),
    { href: `${home}/more`, label: m.more, icon: GRID, under: [...rest, ...own] },
  ];
}
