// The account, orders and seller pages (D-124), drawn without a browser from
// answers of the API that stand here: what is empty says so, what could not
// be read is never called empty, and a refusal is said in words.
import { readdirSync, readFileSync } from "node:fs";

import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import { STANDS } from "@/lib/api/examples.test.data";
import en from "../../messages/en.json";

// They come to the browser only with a problem; here they are drawn at once, as they are.
vi.mock("./seller/OrderLate", async () => ({ ...(await import("./seller/ShopProblem")), ...(await import("./PhotoUpload")), ...(await import("./ProblemMessageForm")), ...(await import("./seller/RiderLink")) }));
vi.mock("./OrderLate", async () => ({ ...(await import("./DigitalPay")), ...(await import("./DigitalItem")), ...(await import("./ReviewForm")) }));
vi.mock("./TelegramOffLate", () => import("./TelegramOff"));
vi.mock("server-only", () => ({}));
/** The page that is open, for the parts that mark it. */
const open = vi.hoisted(() => ({ path: "/en/account" }));
vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => open.path, useSearchParams: () => new URLSearchParams() }));
/** The person who asks; the pages of a shop are the owner's. */
let me: Record<string, unknown> & { sellers: Parameters<typeof whyNot>[0] } = { sellers: [] };
// Where the goods should go is a cookie of the browser (D-180): none is said here.
vi.mock("@/lib/here", () => ({ myPlace: async () => null }));
vi.mock("@/lib/session", () => ({
  getMe: async () => me,
  getSignedIn: async () => me,
  getInsideTelegram: async () => null,
  inAShell: async () => false,
  shopRefuses: async (sellerId: string, capability: string, trading = false) => whyNot(me.sellers, sellerId, capability, trading),
  getSignInMethods: async () => ({ email: true, telegram: true, sms: false, staff_phone_password: false, password_min_length: 10 }),
  getEmailOffer: async () => ({ on: false, reset_minutes: 0, confirm_hours: 0 }),
}));
vi.mock("./TelegramConnection", () => ({ TelegramConnection: () => createElement("i", null, "TELEGRAM") }));
/** Whether a tap on "Withdraw this photo" asks first, photo by photo. */
const photoAsks: boolean[] = [];
vi.mock("./WithdrawPhotoButton", async (original) => {
  const { WithdrawPhotoButton } = await original<typeof import("./WithdrawPhotoButton")>();
  return { WithdrawPhotoButton: (props: Parameters<typeof WithdrawPhotoButton>[0]) => { photoAsks.push(props.asks); return createElement(WithdrawPhotoButton, props); } };
});
/** The API's answers by address, or made from what is asked for there: a
 * number refuses with that status, and an address that is not here failed. */
let answers: Record<string, unknown> = {};
let asked: string[] = [];
vi.mock("@/lib/api/server", () => ({
  serverApi: async () => ({
    GET: async (path: string, options?: { params?: { query?: object } }) => {
      // Every page asks this for its own words (D-200), and nothing of anybody is in it.
      if (path !== "/api/v1/auth/methods") asked.push(path);
      const known = answers[path];
      const answer = typeof known === "function" ? (known as (query: object) => unknown)(options?.params?.query ?? {}) : known;
      if (answer === undefined || typeof answer === "number") return { error: { error: { code: answer === 403 ? "permission_denied" : "unknown" } }, response: { status: answer ?? 500 } };
      return { data: answer, response: { status: 200 } };
    },
  }),
}));

import AccountPage from "../app/[lang]/(shop)/account/page";
import CartPage from "../app/[lang]/(shop)/cart/page";
import CheckoutPage from "../app/[lang]/(shop)/checkout/page";
import OrderPage from "../app/[lang]/(shop)/orders/[id]/page";
import OrdersPage from "../app/[lang]/(shop)/orders/page";
import MyReviewsPage from "../app/[lang]/(shop)/reviews/page";
import TrackPage from "../app/[lang]/(shop)/track/[id]/page";
import BillPage from "../app/[lang]/seller/[sellerId]/bills/[billId]/page";
import BillsPage from "../app/[lang]/seller/[sellerId]/bills/page";
import OwedPage from "../app/[lang]/seller/owed/page";
import CustomersPage from "../app/[lang]/seller/[sellerId]/customers/page";
import SellerLayout from "../app/[lang]/seller/[sellerId]/layout";
import DocumentsPage from "../app/[lang]/seller/[sellerId]/documents/page";
import LegalPage from "../app/[lang]/seller/[sellerId]/legal/page";
import ListingPage from "../app/[lang]/seller/[sellerId]/listings/[productId]/page";
import NewListingPage from "../app/[lang]/seller/[sellerId]/listings/new/page";
import ListingsPage from "../app/[lang]/seller/[sellerId]/listings/page";
import NewOfferPage from "../app/[lang]/seller/[sellerId]/offers/new/page";
import OffersPage from "../app/[lang]/seller/[sellerId]/offers/page";
import ProposePage from "../app/[lang]/seller/[sellerId]/offers/propose/page";
import SellerOrderPage from "../app/[lang]/seller/[sellerId]/orders/[orderId]/page";
import SellerOrdersPage from "../app/[lang]/seller/[sellerId]/orders/page";
import OverviewPage from "../app/[lang]/seller/[sellerId]/page";
import PayoutPage from "../app/[lang]/seller/[sellerId]/payout/page";
import PerformancePage from "../app/[lang]/seller/[sellerId]/performance/page";
import PhotosPage from "../app/[lang]/seller/[sellerId]/photos/[productId]/page";
import SellerReviewsPage from "../app/[lang]/seller/[sellerId]/reviews/page";
import SellerEntry from "../app/[lang]/seller/page";
import StorePage from "../app/[lang]/seller/[sellerId]/store/page";
import TeamPage from "../app/[lang]/seller/[sellerId]/team/page";
import { tellNextPage } from "../lib/next-page";
import { whyNot } from "../lib/shops";
import * as ui from "../lib/ui";
import { fill, type Messages } from "../lib/i18n";
import { isAsSent } from "../lib/listing";
import { SellerDecision } from "./admin/StaffActions";
import { OwedBills } from "./OwedBills";
import { BottomNav } from "./BottomNav";
import { SellerNav } from "./seller/SellerNav";
import { SiteHeader } from "./SiteHeader";
import { BRAND } from "@/lib/brand";

const ID = "00000000-0000-4000-8000-000000000001";
/** What an owner may do (C.3), as `/me` and the shop's own answer say it. */
const OWNER = ["handle_orders", "manage_offers", "propose_products", "reply_to_reviews", "see_buyer_contact", "see_performance", "see_statements", "edit_store", "manage_staff", "change_legal_details", "change_payout_account", "transfer_or_close"];
const shop = (over: object = {}) => ({ seller_id: ID, trade_name: "Hana Phones", role: "owner", status: "active", review_state: "approved", review_note: null, store_slug: "hana-phones", capabilities: OWNER, ...over });
type Page = (props: never) => Promise<ReactElement>;
/** Where a page sends its reader instead of being drawn. */
const sentTo = (page: unknown, query: Record<string, string>) =>
  draw(page, query).then(() => null, (error: { digest?: string }) => error.digest?.split(";").slice(0, 3).join(" ") ?? error);
const draw = async (page: unknown, query: Record<string, string> = {}) => {
  const shown = renderToStaticMarkup(await (page as Page)({ params: Promise.resolve({ lang: "en", id: ID, sellerId: ID, orderId: ID, productId: ID, billId: ID }), searchParams: Promise.resolve(query) } as never)).replaceAll("&amp;", "&").replaceAll("&#x27;", "'");
  // Whatever page it is, a moment is written for people.
  expect(words(shown)).not.toMatch(/\d{4}-\d{2}-\d{2}T|undefined|NaN|\[object/);
  return shown;
};

/** The words of a page, those of one element apart from the next. */
const words = (html: string) => html.replace(/<[^>]*>/g, "|").replace(/\|+/g, "|").replace(/^\||\|$/g, "");
const links = (html: string) => [...html.matchAll(/<a [^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/g)].map(([, href, inside]) => [href, words(inside!)]);

const SHOP = "/api/v1/seller/{seller_id}";
const { account: a, orders: o, reviews: r, seller: s, listings: l } = en;
/** What each reading says when there is nothing: words that are a lie when it failed. */
const NOTHING: Record<string, string[]> = {
  "/api/v1/me/addresses": [a.addressNone, a.addressesNone],
  "/api/v1/me/notifications": [a.notificationsNone],
  "/api/v1/me/data-requests": [a.requestsNone],
  "/api/v1/me/orders": [o.empty, o.toReceiveNone],
  "/api/v1/me/reviews/pending": [r.pendingNone],
  "/api/v1/me/reviews": [r.empty],
  "/api/v1/search": [s.addOfferNone],
  [`${SHOP}/orders`]: [s.empty],
  [`${SHOP}/offers`]: [s.noOffers],
  [`${SHOP}/listings`]: [l.empty],
  [`${SHOP}/products/{product_id}/photos`]: [s.photosNone],
  [`${SHOP}/reviews`]: [s.reviewsNone],
  [`${SHOP}/customers`]: [s.customersNone],
  [`${SHOP}/weekly-reports`]: [s.weeklyNone],
  [`${SHOP}/bills`]: [s.billsNone],
  [`${SHOP}/documents`]: [s.docNone],
  [`${SHOP}/payout-accounts`]: [s.payoutNone],
  [`${SHOP}/summary`]: [s.newOrdersNone, s.nothingToPay],
};
/** Every page with the readings whose emptiness it tells, and how it is opened. */
const TELLS: [string, unknown, string[], Record<string, string>?][] = [
  ["the account's menu", AccountPage, ["/api/v1/me/addresses"], { show: "menu" }],
  ["the whole account", AccountPage, ["/api/v1/me/addresses", "/api/v1/me/notifications", "/api/v1/me/data-requests"]],
  ["the orders", OrdersPage, ["/api/v1/me/orders"]],
  ["the orders to receive", OrdersPage, ["/api/v1/me/orders"], { show: "to_receive" }],
  ["the reviews", MyReviewsPage, ["/api/v1/me/reviews/pending", "/api/v1/me/reviews"]],
  ["the shop's overview", OverviewPage, [`${SHOP}/summary`]],
  ["the shop's orders", SellerOrdersPage, [`${SHOP}/orders`]],
  ["the shop's offers", OffersPage, [`${SHOP}/offers`]],
  ["finding a product to offer", NewOfferPage, ["/api/v1/search"], { q: "nokia" }],
  ["the shop's listings", ListingsPage, [`${SHOP}/listings`]],
  ["the shop's photos of a product", PhotosPage, [`${SHOP}/products/{product_id}/photos`]],
  ["the shop's reviews", SellerReviewsPage, [`${SHOP}/reviews`]],
  ["the shop's customers", CustomersPage, [`${SHOP}/customers`]],
  ["the shop's figures", PerformancePage, [`${SHOP}/weekly-reports`]],
  ["the shop's bills", BillsPage, [`${SHOP}/bills`]],
  ["the shop's documents", DocumentsPage, [`${SHOP}/documents`]],
  ["the shop's payout accounts", PayoutPage, [`${SHOP}/payout-accounts`]],
];
/** What the API says of the places in the shop's team (D-127). */
const room = (over: object = {}) => ({ can_invite: true, reason: null, roles: ["manager"], seats: 2, members: 1, places_free: 1, invitations: [], ...over });

/** The one thing each page is about. */
const ABOUT: [string, unknown, string][] = [
  ["the orders", OrdersPage, "/api/v1/me/orders"],
  ["an order", OrderPage, "/api/v1/me/orders/{order_id}"],
  ["the reviews", MyReviewsPage, "/api/v1/me/reviews/pending"],
  ["the shop's overview", OverviewPage, SHOP],
  ["the shop's orders", SellerOrdersPage, `${SHOP}/orders`],
  ["an order of the shop", SellerOrderPage, `${SHOP}/orders/{seller_order_id}`],
  ["the shop's offers", OffersPage, `${SHOP}/offers`],
  ["the shop's listings", ListingsPage, `${SHOP}/listings`],
  ["a listing", ListingPage, `${SHOP}/listings/{product_id}`],
  ["the shop's photos of a product", PhotosPage, `${SHOP}/products/{product_id}/photos`],
  ["the shop's reviews", SellerReviewsPage, `${SHOP}/reviews`],
  ["the shop's customers", CustomersPage, `${SHOP}/customers`],
  ["the shop's figures", PerformancePage, `${SHOP}/performance`],
  ["the shop's bills", BillsPage, `${SHOP}/bills`],
  ["a bill", BillPage, `${SHOP}/bills/{bill_id}`],
  ["the shop's page settings", StorePage, `${SHOP}/store`],
  ["the shop's team", TeamPage, `${SHOP}/members`],
  ["the shop's documents", DocumentsPage, `${SHOP}/documents`],
  ["the shop's legal details", LegalPage, `${SHOP}/legal`],
  ["the shop's payout accounts", PayoutPage, `${SHOP}/payout-accounts`],
];

beforeEach(() => {
  asked = [];
  open.path = "/en/account";
  me = { id: "u", name: "Hana", phone: "+251911000000", email: null, language: "en", unread_notifications: 0, sellers: [shop()] };
  answers = {
    ...Object.fromEntries(Object.keys(NOTHING).map((path) => [path, []])),
    "/api/v1/me/orders/count": { to_receive: 0 },
    // What the shop's team has room for (D-127): the team page asks this too.
    [`${SHOP}/invitations`]: room(),
    "/api/v1/me/telegram": { available: true, state: "none", telegram_messages_on: false },
    "/api/v1/delivery/zones": [],
    "/api/v1/search": { results: [] },
    [SHOP]: { id: ID, status: "active", review_state: "approved", role: "owner", verification_level: 2, capabilities: OWNER, checks: {}, missing: [], review_note: null, store: { name: "Hana Phones" } },
    [`${SHOP}/dashboard`]: { active_offers: 0, paused_offers: 0, prices_to_confirm: 0, low_stock_offers: 0 },
    [`${SHOP}/summary`]: { month: "2026-12-01", orders_paused_since: null, orders: { new: 0, answer_first: null, to_prepare: 0 }, sales: { completed: 0, value_santim: 0 }, fees: { month_santim: 0, bills_to_pay: 0, to_pay_santim: 0, due_at: null, founding_free_until: null } },
    [`${SHOP}/performance`]: { orders_received: 0, completed_value_santim: 0 },
    [`${SHOP}/bills`]: { pause_after_days: 14, bills: [], founding_free_until: null, orders_paused_since: null, accounts: [] },
  };
});

describe("the pages of the account and of a shop", () => {
  it("say so when there is nothing, and never when it could not be read", async () => {
    for (const [name, page, paths, query] of TELLS) {
      const html = await draw(page, query);
      for (const path of paths) expect(NOTHING[path]!.some((words) => html.includes(words)), `${name}: ${path}`).toBe(true);
      for (const path of paths) {
        const all = answers;
        answers = Object.fromEntries(Object.entries(all).filter(([address]) => address !== path));
        const shown = await draw(page, query).catch((error: Error) => error);
        if (shown instanceof Error) expect(shown.message, `${name}: ${path}`).toBe("the API answered 500");
        else for (const words of NOTHING[path]!) expect(shown, `${name}: ${path}`).not.toContain(words);
        answers = all;
      }
    }
  });

  it.each(ABOUT)("say in words what is refused, as the page's own heading, and show no empty page for it: %s", async (_name, page, path) => {
    answers[path] = 403;
    const html = await draw(page);
    const words = path.startsWith("/api/v1/me/") ? o.staffOnly : en.apiErrors.permission_denied;
    expect(html).toMatch(new RegExp(`<h1 [^>]*>${words}</h1>`));
    expect(html.split("<h1 ")).toHaveLength(2);
    for (const nothing of Object.values(NOTHING).flat()) expect(html).not.toContain(nothing);
  });

  it.each(ABOUT)("call gone only what the API does not know: %s", async (_name, page, path) => {
    answers[path] = 500;
    const thrown = await draw(page).then(() => null, (error: { digest?: string; message: string }) => error);
    expect(thrown?.digest).toBeUndefined();
    expect(thrown?.message).toBe("the API answered 500");
    answers[path] = 404;
    expect((await draw(page).then(() => null, (error: { digest?: string }) => error))?.digest).toContain("404");
  });

  it("show the rest of the account when one part of it could not be read, and say so there", async () => {
    delete answers["/api/v1/me/notifications"];
    const html = await draw(AccountPage);
    expect(html.split(en.apiErrors.server_unavailable)).toHaveLength(2);
    expect(html.indexOf(en.apiErrors.server_unavailable)).toBeGreaterThan(html.indexOf('id="messages"'));
    expect(html).toContain(a.addressesNone);
  });

  it("say on every part of the account, once, that somebody asked to recover it", async () => {
    for (const show of ["", "menu", "profile", "addresses", "security", "messages", "language", "help"]) {
      const query: Record<string, string> = show ? { show } : {};
      me.recovery_pending = false;
      expect(await draw(AccountPage, query), show).not.toContain(a.recoveryAsked);
      me.recovery_pending = true;
      expect((await draw(AccountPage, query)).split(a.recoveryAsked), show).toHaveLength(2);
    }
  });

  it("give each part of the account one heading of its own and the way back, and the menu the way out", async () => {
    const back = (html: string) => links(html).filter(([href]) => href === "/en/account?show=menu");
    for (const show of ["profile", "addresses", "security", "messages", "language", "help"]) {
      const html = await draw(AccountPage, { show });
      expect(html.split("<h1 "), show).toHaveLength(2);
      expect(back(html), show).toEqual([["/en/account?show=menu", a.title]]);
      expect(html, show).not.toContain(`>${en.auth.signOut}<`);
    }
    for (const query of [{ show: "menu" }, {}] as Record<string, string>[]) {
      const html = await draw(AccountPage, query);
      expect(html.split("<h1 ")).toHaveLength(2);
      expect(back(html)).toEqual([]);
      expect(html.split(`>${en.auth.signOut}<`)).toHaveLength(2);
    }
  });

  it("are reached through the menu from every bar of the site, for whoever is signed in", () => {
    const t = en as unknown as Messages;
    const bars = [createElement(BottomNav, { lang: "en", t }), createElement(SiteHeader, { lang: "en", t, person: { who: "+251911000000", shopId: ID } })];
    for (const bar of bars) {
      const account = links(renderToStaticMarkup(bar)).filter(([, name]) => /account/i.test(name!)).map(([href]) => href);
      expect(account.length).toBeGreaterThan(0);
      expect(new Set(account)).toEqual(new Set(["/en/account?show=menu"]));
    }
  });

  it("mark the language the page is in, not the other one", async () => {
    const chosen = [...(await draw(AccountPage, { show: "language" })).matchAll(/<a [^>]*aria-current="true"[^>]*>(.*?)<\/a>/g)].map(([, inside]) => words(inside!));
    expect(chosen).toEqual([en.menu.english]);
  });

  it("open the form for the first address at once, and fold it where there is one, or among all the parts", async () => {
    const form = (html: string) => new RegExp(`<details ([^>]*)><summary[^>]*>(?:<[^>]*>)*${a.addressAdd}`).exec(html)?.[1];
    expect(await draw(AccountPage, { show: "addresses" }).then(form)).toContain('open=""');
    expect(await draw(AccountPage).then(form)).not.toContain("open");
    answers["/api/v1/me/addresses"] = [{ id: "a", recipient_name: "Hana", phone: "+251911000000", zone_id: "z", area_name_en: "Bole Atlas", area_name_am: "ቦሌ አትላስ", landmark: "Blue gate", driver_notes: null, gate_photo_url: null }];
    expect(await draw(AccountPage, { show: "addresses" }).then(form)).not.toContain("open");
  });

  it("open one another as every page of the shop does, with a sign that the next one is on its way", () => {
    const files = (folder: URL): URL[] => readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
      const at = new URL(encodeURIComponent(entry.name) + (entry.isDirectory() ? "/" : ""), folder);
      return entry.isDirectory() ? files(at) : /(?<!\.test)\.tsx$/.test(entry.name) ? [at] : [];
    });
    const app = new URL("../app/%5Blang%5D/", import.meta.url);
    const all = [...["account", "cart", "checkout", "orders", "reviews", "track"].map((name) => new URL(`(shop)/${name}/`, app)), new URL("seller/", app), new URL("./seller/", import.meta.url)].flatMap(files);
    expect(all.length).toBeGreaterThan(30);
    for (const file of all) {
      const source = readFileSync(file, "utf8");
      expect(source, file.pathname).not.toContain('from "next/link"');
      expect(source, file.pathname).not.toContain('method="get"');
    }
  });

  it("lead from an older page of orders that nothing is left on to the newest ones", async () => {
    expect(await sentTo(OrdersPage, { before: ID })).toBe("NEXT_REDIRECT replace /en/orders");
    expect(await sentTo(OrdersPage, { show: "to_receive", before: ID })).toBe("NEXT_REDIRECT replace /en/orders?show=to_receive");
    expect(await sentTo(OrdersPage, { show: "to_receive" })).toBeNull();
  });

  it("tell someone who is no member of the shop so, in the first line of the page, and show none of it", async () => {
    me.sellers = [];
    const html = await draw(({ params }: { params: never }) => SellerLayout({ params, children: "THE SHOP'S PAGE" }));
    const main = html.slice(html.indexOf("<main"));
    expect(main).toMatch(new RegExp(`^<main [^>]*><h1 [^>]*>${s.title}</h1>.*?<p [^>]*>${s.notMember}</p>.*href="/en/seller"`));
    expect(html).not.toContain("THE SHOP'S PAGE");
  });

  it("name the category of a product a shop may sell, and never show its code", async () => {
    answers["/api/v1/search"] = { results: [{ product_id: "p", slug: "galaxy-a16", name: "Galaxy A16", brand: "Samsung", category_path: "electronics/phones" }] };
    answers["/api/v1/catalog/categories"] = [{ id: "1", slug: "electronics", name: "Electronics", position: 1, is_active: true, children: [{ id: "2", slug: "phones", name: "Phones and tablets", position: 1, is_active: true, children: [] }] }];
    const html = await draw(NewOfferPage, { q: "galaxy" });
    expect(html).toContain("Samsung · Phones and tablets<");
    expect(html).not.toContain("electronics/phones");
    delete answers["/api/v1/catalog/categories"];
    const without = await draw(NewOfferPage, { q: "galaxy" });
    expect(without).toContain(">Samsung<");
    expect(without).not.toContain("electronics/phones");
  });

  it("call a member of the team without a name by the phone number, once", async () => {
    const member = { id: "m", user_id: "other", name: null as string | null, phone: "+251911000777", role: "manager", created_at: "2026-12-01T09:00:00Z", can_invite: false };
    answers[`${SHOP}/members`] = [member];
    expect((await draw(TeamPage)).split(member.phone)).toHaveLength(2);
    answers[`${SHOP}/members`] = [{ ...member, name: "Abel" }];
    const named = await draw(TeamPage);
    expect(named).toContain(">Abel<");
    expect(named.split(member.phone)).toHaveLength(2);
  });

  it("list a customer's orders one under the other, each the way to it, in words right for one and for many", async () => {
    const order = { seller_order_id: "00000000-0000-4000-8000-000000000009", order_code: "MX-ABC234", status: "completed", placed_at: "2026-12-01T09:00:00Z", total_santim: 1710000 };
    const customer = { name: "Demo Buyer", phone: "+251911000778", area_name: "Bole Atlas", orders: 1, completed_orders: 1, last_order_at: "2026-12-01T09:00:00Z", recent_orders: [order] };
    answers[`${SHOP}/customers`] = [customer];
    const html = await draw(CustomersPage);
    expect(html).toContain("Orders: 1 · completed: 1");
    const link = html.slice(html.indexOf(`href="/en/seller/${ID}/orders/${order.seller_order_id}"`));
    expect(link.slice(0, link.indexOf("</a>")).replace(/<[^>]*>/g, "|")).toMatch(/Order MX-ABC234\|+Completed\|+ETB 17,100\|/);
  });

  it("call the orders that came in and the ones the shop accepted by different words", () => {
    for (const words of [en.seller, am.seller]) {
      expect(words.perfReceived).not.toContain(words.perfConfirmed);
      const figures = Object.entries(words).filter(([key, text]) => key.startsWith("perf") && !text.includes("{")).map(([, text]) => text);
      expect(new Set(figures).size).toBe(figures.length);
    }
  });

  it("leave air above and below the words of a button that need a second line", () => {
    for (const name of ["BUTTON", "BUTTON_QUIET", "BUTTON_DANGER", "BUTTON_FINAL", "CHIP", "CHIP_CHOSEN"] as const) expect(ui[name], name).toMatch(/ py-1\.5 /);
    for (const file of ["EmailForms", "SignInForm", "TelegramSignIn"]) {
      const source = readFileSync(new URL(`./${file}.tsx`, import.meta.url), "utf8");
      for (const classes of source.match(/"[^"]*\bmin-h-12\b[^"]*\bbg-highland\b[^"]*"/g) ?? [""]) expect(classes, file).toContain(" py-1.5 ");
    }
  });

  it("go on past the first page of orders, the buyer's and a shop's, and leave none out", async () => {
    const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
    const shown = (html: string) => links(html).flatMap(([href]) => /\/orders\/[0-9-]*?(\d{12})$/.exec(href!)?.[1] ?? []).map(Number);
    const down = (from: number, to: number) => Array.from({ length: from - to + 1 }, (_, index) => from - index);
    /** The API: the newest of a status, as many as asked for, before an order. */
    const listed = (all: { id: string; status: string }[]) => ({ status, before, limit }: { status?: string; before?: string; limit: number }) =>
      all.filter((one) => (!status || one.status === status) && (!before || one.id < before)).slice(0, limit);

    const mine = down(21, 1).map((n) => ({ id: id(n), code: `MX-${n}`, status: "in_progress", created_at: "2026-12-01T09:00:00Z", grand_total_santim: 100, seller_orders: ["A", "B"].map((store_name) => ({ store_name, status: "ready", items: [] })) }));
    answers["/api/v1/me/orders"] = listed(mine);
    const newest = await draw(OrdersPage, { show: "to_receive" });
    expect(newest).toContain("Order MX-21 · 1 Dec 2026<");
    expect(shown(newest)).toEqual(down(21, 2));
    expect(links(newest).at(-1)).toEqual([`/en/orders?show=to_receive&before=${id(2)}`, o.older]);
    const oldest = await draw(OrdersPage, { show: "to_receive", before: id(2) });
    expect(shown(oldest)).toEqual([1]);
    expect(links(oldest).at(-1)).toEqual(["/en/orders?show=to_receive", o.newest]);
    answers["/api/v1/me/orders"] = listed(mine.slice(0, 20));
    expect(await draw(OrdersPage)).not.toContain(o.older);

    // What a shop has to pack are two statuses, each asked for by itself.
    const theirs = down(60, 1).map((n) => ({ id: id(n), order_code: `MX-${n}`, status: n % 3 ? "confirmed" : "paid", placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method: "digital", total_santim: 100, estimated_fee_santim: 0, items: [] }));
    answers[`${SHOP}/orders`] = listed(theirs);
    const tab = `/en/seller/${ID}/orders?tab=confirmed`;
    const first = await draw(SellerOrdersPage, { tab: "confirmed" });
    expect(shown(first)).toEqual(down(60, 11));
    expect(links(first).at(-1)).toEqual([`${tab}&before=${id(11)}`, o.older]);
    const second = await draw(SellerOrdersPage, { tab: "confirmed", before: id(11) });
    expect(shown(second)).toEqual(down(10, 1));
    expect(links(second).at(-1)).toEqual([tab, o.newest]);
    // An older page whose orders have all moved on since leads to the newest ones.
    expect(await sentTo(SellerOrdersPage, { tab: "confirmed", before: id(1) })).toBe(`NEXT_REDIRECT replace ${tab}`);
    expect(await sentTo(SellerOrdersPage, { tab: "ready" })).toBeNull();
    // Its offers and its listings: the newest first, as many to a page, on to the oldest.
    const offers = down(51, 1).map((n) => ({ id: id(n), product_id: id(n), product_name: `Offer ${n}`, unit: "piece", most_per_order: null, variant_label: "", condition: "new", status: "active", price_santim: 100, on_hand: 1, reserved: 0, available: 1, on_the_way: 0, is_low_stock: false, needs_confirmation: false, price_confirmed_at: "2026-12-20T09:00:00Z", is_own_listing: false, digital_delivery: null, made_to_order_days: null, thumb_url: null }));
    const things = down(51, 1).map((n) => ({ product_id: id(n), title: `Offer ${n}`, unit: "piece", slug: "s", category_name: "Home", price_santim: 100, available: 1, made_to_order_days: null, digital_delivery: null, handmade: false, thumb_url: null, status: "published", offer_status: "active", shown_to_buyers: true, removed_by_staff: false, created_at: "2026-12-01T09:00:00Z" }));
    answers[`${SHOP}/offers`] = (query: { newest_first?: boolean; limit: number }) => (query.newest_first ? listed(offers as never)(query) : offers.toReversed().slice(0, query.limit));
    answers[`${SHOP}/listings`] = listed(things.map((thing) => ({ ...thing, id: thing.product_id })) as never);
    for (const [page, path, more] of [[OffersPage, "offers", s.olderOffers], [ListingsPage, "listings", l.older]] as const) {
      const names = (html: string) => [...html.matchAll(/>Offer (\d+)</g)].map(([, n]) => Number(n));
      const newestFirst = await draw(page);
      expect(names(newestFirst), path).toEqual(down(51, 2));
      expect(links(newestFirst).at(-1), path).toEqual([`/en/seller/${ID}/${path}?before=${id(2)}`, more]);
      const last = await draw(page, { before: id(2) });
      expect(names(last), path).toEqual([1]);
      expect(links(last).at(-1), path).toEqual([`/en/seller/${ID}/${path}`, o.newest]);
      expect(await sentTo(page, { before: id(1) }), path).toBe(`NEXT_REDIRECT replace /en/seller/${ID}/${path}`);
    }
    // Where one status could not be read, the others alone are never called the shop's orders.
    answers[`${SHOP}/orders`] = (query: { status: string; limit: number }) => (query.status === "paid" ? 500 : listed(theirs)(query));
    await expect(draw(SellerOrdersPage, { tab: "confirmed" })).rejects.toThrow("the API answered 500");
  });

  it("mark the view of a list that is open, for a screen reader too, and say what is not there in it", async () => {
    const open = (html: string) => [...html.matchAll(/<a [^>]*aria-current="page"[^>]*>(.*?)<\/a>/g)].map(([, inside]) => words(inside!));
    const views: [unknown, Record<string, string>, string, string?][] = [
      [OrdersPage, {}, a.allOrders, o.empty],
      [OrdersPage, { show: "to_receive" }, a.toReceive, o.toReceiveNone],
      [MyReviewsPage, {}, a.toReview],
      [SellerOrdersPage, {}, s.tab_placed],
      [SellerOrdersPage, { tab: "confirmed" }, s.tab_confirmed],
      [SellerOrdersPage, { tab: "all" }, s.tab_all],
      [PerformancePage, { days: "7" }, "Last 7 days"],
    ];
    for (const [page, query, view, none] of views) {
      const html = await draw(page, query);
      expect(open(html), view).toEqual([view]);
      if (none) expect([o.empty, o.toReceiveNone].filter((text) => html.includes(text)), view).toEqual([none]);
    }
  });

  it("name the first thing of an order in the list, and say how many others there are", async () => {
    const order = (...titles: string[]) => ({ id: ID, code: "MX-ABC234", status: "in_progress", created_at: "2026-12-01T09:00:00Z", grand_total_santim: 100, seller_orders: titles.map((title) => ({ store_name: "A", status: "ready", items: [{ title, unit: "piece", quantity: 2, thumb_url: null }] })) });
    for (const [titles, says] of [[["Phone"], "2 × Phone|"], [["Phone", "Case", "Cable"], "2 × Phone and 2 more|"]] as const) {
      answers["/api/v1/me/orders"] = [order(...titles)];
      expect(words(await draw(OrdersPage))).toContain(says);
    }
    // A name in the other language says which it is, as on the order's own page (D-149).
    answers["/api/v1/me/orders"] = [order("ነጭ ጀበና")];
    expect(await draw(OrdersPage)).toContain('2 × <span lang="am">ነጭ ጀበና</span></p>');
    answers["/api/v1/me/orders"] = [order("Phone")];
    expect(await draw(OrdersPage)).toContain("2 × Phone</p>");
  });

  it("call no order completed while the buyer still has something to do there", async () => {
    const part = (store_name: string, status: string) => ({ id: store_name, store_name, status, delivery_method: "seller_rider", items: [], events: [], shipment: {}, items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0 });
    const order = (...statuses: string[]) => ({ id: ID, code: "MX-ABC234", status: "completed", created_at: "2026-12-01T09:00:00Z", items_total_santim: 0, delivery_total_santim: 0, grand_total_santim: 0, address: {}, is_guest: false, seller_orders: statuses.map((status, index) => part(`Shop ${index}`, status)) });
    const link = { expires: "1", signature: "s".repeat(20) };
    for (const [statuses, says] of [[["completed", "delivered"], en.status.delivered], [["declined", "disputed"], en.status.disputed], [["completed", "declined"], en.status.completed]] as const) {
      answers["/api/v1/me/orders"] = [order(...statuses)];
      expect(await draw(OrdersPage), says).toMatch(new RegExp(`rounded-full border [^>]*>${says}<`));
      for (const [page, address, query] of [[OrderPage, "/api/v1/me/orders/{order_id}", {}], [TrackPage, "/api/v1/track/{order_id}", link]] as const) {
        answers[address] = order(...statuses);
        answers["/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/alternatives"] = [];
        expect(await draw(page, query), `${address}: ${says}`).toMatch(new RegExp(` · ${says}</p>`));
      }
    }
  });

  it("give the code for the goods to the person who ordered, with its warning, on the order and on a guest's link", async () => {
    const part = (handover_code: string | null) => ({ id: "A", store_name: "Hana Phones", status: "out_for_delivery", delivery_method: "seller_rider", items: [], events: [], shipment: {}, items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0, handover_code });
    const link = { expires: "1", signature: "s".repeat(20) };
    for (const code of ["482913", null]) {
      answers["/api/v1/me/orders/{order_id}"] = answers["/api/v1/track/{order_id}"] = { id: ID, code: "MX-ABC234", status: "in_progress", created_at: "2026-12-01T08:00:00Z", items_total_santim: 0, delivery_total_santim: 0, grand_total_santim: 0, address: {}, is_guest: true, seller_orders: [part(code)] };
      for (const [page, query] of [[OrderPage, {}], [TrackPage, link]] as const) {
        const html = await draw(page, query);
        expect([html.includes(">482913<"), html.includes(o.handoverWarning)]).toEqual([code !== null, code !== null]);
      }
    }
  });

  it("say when the photos of a problem could not be read, and nothing where there are none", async () => {
    const part = { id: "A", store_name: "Hana Phones", status: "disputed", delivery_method: "seller_rider", items: [], events: [], shipment: {}, items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0, problem: { stage: "shop", wish: "unknown", goods: [], offer: null, answer_due_at: "2026-12-04T09:00:00Z", decision_due_at: "2026-12-06T09:00:00Z", settled_by: null, do_by: null, said_done_at: null, done_by: null, staff_why: null, problem_type: "damaged", description: "A scratch", status: "open", messages: [], decision: null } };
    answers["/api/v1/me/orders/{order_id}"] = { id: ID, code: "MX-ABC234", status: "in_progress", created_at: "2026-12-01T08:00:00Z", items_total_santim: 0, delivery_total_santim: 0, grand_total_santim: 0, address: {}, is_guest: false, seller_orders: [part] };
    const photos = "/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/photos";
    const says = async () => { const html = await draw(OrderPage); return [en.apiErrors.server_unavailable, o.problemPhotos].map((text) => html.includes(text)); };
    expect(await says()).toEqual([true, false]);
    answers[photos] = [];
    expect(await says()).toEqual([false, false]);
    answers[photos] = [{ id: "p", url: "/p.webp", uploaded_by: "buyer", created_at: "2026-12-01T09:00:00Z" }];
    expect(await says()).toEqual([false, true]);
  });

  it("tell only the person who ordered why a part ended, never whoever else has the link to follow it", async () => {
    // The API leaves the words out (test_d124_…); the page would not say them either.
    const said = "The buyer never answers the telephone";
    const part = { id: "A", store_name: "Hana Phones", status: "returned", delivery_method: "seller_rider", items: [], events: [{ to_status: "delivery_failed", reason: said, occurred_at: "2026-12-01T09:00:00Z" }, { to_status: "returned", reason: said, occurred_at: "2026-12-02T09:00:00Z" }], shipment: {}, closed_reason: said, items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0 };
    const link = { expires: "1", signature: "s".repeat(20) };
    for (const is_guest of [false, true]) {
      const order = { id: ID, code: "MX-ABC234", status: "cancelled", created_at: "2026-12-01T08:00:00Z", items_total_santim: 0, delivery_total_santim: 0, grand_total_santim: 0, address: {}, is_guest, seller_orders: [part] };
      answers["/api/v1/track/{order_id}"] = answers["/api/v1/me/orders/{order_id}"] = order;
      answers["/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/alternatives"] = [];
      expect((await draw(TrackPage, link)).includes(said)).toBe(is_guest);
      // Once as why it ended, and beside each step of the history.
      expect((await draw(OrderPage)).split(said).length - 1).toBeGreaterThanOrEqual(3);
    }
  });

  it("say on a guest's link to look first and pay then only while something is still to be handed over", async () => {
    const link = { expires: "1", signature: "s".repeat(20) };
    const part = (status: string, delivery_method: string) => ({ id: status, store_name: "Hana Phones", status, delivery_method, items: [], events: [], shipment: {}, items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0 });
    const advised = async (...parts: [string, string][]) => {
      answers["/api/v1/track/{order_id}"] = { id: ID, code: "MX-ABC234", status: "in_progress", created_at: "2026-12-01T08:00:00Z", items_total_santim: 0, delivery_total_santim: 0, grand_total_santim: 0, address: {}, is_guest: true, seller_orders: parts.map(([status, method]) => part(status, method)) };
      return (await draw(TrackPage, link)).includes(en.product.inspect);
    };
    expect(await advised(["out_for_delivery", "seller_rider"])).toBe(true);
    expect(await advised(["completed", "seller_rider"], ["ready", "shop_collection"])).toBe(true);
    for (const over of ["delivered", "completed", "cancelled", "declined", "returned"]) expect(await advised([over, "seller_rider"]), over).toBe(false);
    expect(await advised(["confirmed", "digital"])).toBe(false);
  });

  it("say of an order that nothing is to be paid for it once every part came to nothing", async () => {
    const part = (status: string) => ({ id: status, store_name: "Hana Phones", status, delivery_method: "seller_rider", items: [], events: [], shipment: {}, items_total_santim: 500_00, delivery_fee_santim: 0, total_santim: 500_00 });
    const order = { id: ID, code: "MX-ABC234", status: "cancelled", created_at: "2026-12-01T08:00:00Z", items_total_santim: 1_000_00, delivery_total_santim: 0, grand_total_santim: 1_000_00, address: {}, is_guest: false, seller_orders: [part("cancelled"), part("declined")] };
    answers["/api/v1/me/orders"] = [order];
    answers["/api/v1/me/orders/{order_id}"] = answers["/api/v1/track/{order_id}"] = order;
    answers["/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/alternatives"] = [];
    for (const [page, query] of [[OrdersPage, {}], [OrderPage, {}], [TrackPage, { expires: "1", signature: "s".repeat(20) }]] as const) {
      const shown = words(await draw(page, query));
      expect(shown).toContain(o.nothingToPay);
      expect(shown).not.toContain("Total ETB");
    }
  });

  it("say of a delivery that failed what comes next, and why it failed only to the person who ordered", async () => {
    const why = "Nobody opened the gate";
    const part = { id: "A", store_name: "Hana Phones", status: "delivery_failed", delivery_method: "seller_rider", items: [], events: [], shipment: { failure_reason: why }, items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0 };
    answers["/api/v1/me/orders/{order_id}"] = answers["/api/v1/track/{order_id}"] = { id: ID, code: "MX-ABC234", status: "in_progress", created_at: "2026-12-01T08:00:00Z", items_total_santim: 0, delivery_total_santim: 0, grand_total_santim: 0, address: {}, is_guest: false, seller_orders: [part] };
    for (const [page, query, told] of [[OrderPage, {}, true], [TrackPage, { expires: "1", signature: "s".repeat(20) }, false]] as const) {
      const html = await draw(page, query);
      expect(html).toContain(o.failedNext);
      expect(html).toContain(`>${en.steps.failed}<`);
      expect(html.includes(why)).toBe(told);
    }
  });

  it("call collected, not delivered, what the buyer fetched from every shop of the order", async () => {
    const part = (id: string, delivery_method: string) => ({ id, store_name: id, status: "delivered", delivery_method, items: [], events: [{ to_status: "delivered", occurred_at: "2026-12-02T09:00:00Z", reason: null }], shipment: {}, items_total_santim: 0, delivery_fee_santim: 0, total_santim: 0 });
    const order = (...methods: string[]) => ({ id: ID, code: "MX-ABC234", status: "completed", created_at: "2026-12-01T08:00:00Z", items_total_santim: 0, delivery_total_santim: 0, grand_total_santim: 0, address: {}, is_guest: false, seller_orders: methods.map((method, index) => part(`Shop ${index}`, method)) });
    for (const [methods, collected] of [[["shop_collection"], true], [["shop_collection", "shop_collection"], true], [["shop_collection", "seller_rider"], false]] as const) {
      answers["/api/v1/me/orders"] = [order(...methods)];
      answers["/api/v1/me/orders/{order_id}"] = order(...methods);
      expect((await draw(OrdersPage)).includes(`>${en.steps.collected}<`), methods.join()).toBe(true);
      const page = words(await draw(OrderPage));
      expect(page.includes(`|${en.steps.collected}|`), methods.join()).toBe(true);
      expect(page.includes(`|${en.status.delivered}|`), methods.join()).toBe(!collected);
    }
  });

  it("put each number of the account beside its own way, and name every shop of the person", async () => {
    answers["/api/v1/me/orders/count"] = { to_receive: 2 };
    answers["/api/v1/me/reviews/pending"] = [{}, {}, {}];
    const second = ID.replace(/1$/, "2");
    me.sellers = [ID, second].map((seller_id) => shop({ seller_id, trade_name: `Shop ${seller_id.slice(-1)}` }));
    const menu = links(await draw(AccountPage, { show: "menu" }));
    for (const way of [["/en/orders?show=to_receive", `2|${a.toReceive}`], ["/en/reviews", `3|${a.toReview}`], ["/en/orders", a.allOrders]]) expect(menu).toContainEqual(way);
    expect(menu.filter(([href]) => href!.startsWith("/en/seller/")).map(([href, text]) => [href, text!.split("|").at(-1)])).toEqual([[`/en/seller/${ID}`, "Shop 1"], [`/en/seller/${second}`, "Shop 2"]]);
    expect(links(await draw(OrdersPage)).slice(0, 3)).toEqual([["/en/orders", a.allOrders], ["/en/orders?show=to_receive", `${a.toReceive}|2`], ["/en/reviews", `${a.toReview}|3`]]);
  });

  it("invite to sell only who has no shop, or whose shop is closed", async () => {
    const invited = async () => links(await draw(AccountPage, { show: "menu" })).filter(([href]) => href === "/en/seller").map(([, text]) => text!.split("|")[0]);
    expect(await invited()).toEqual([]);
    for (const sellers of [[], [shop({ status: "closed" })]]) {
      me.sellers = sellers;
      expect(await invited()).toEqual([a.becomeSeller]);
    }
  });

  it("say in the list, as on the order, what is still to be paid once a shop's part came to nothing", async () => {
    const part = (status: string, total_santim: number) => ({ id: status, store_name: "Hana Phones", status, delivery_method: "seller_rider", items: [], events: [], shipment: {}, items_total_santim: total_santim, delivery_fee_santim: 0, total_santim });
    const order = { id: ID, code: "MX-ABC234", status: "in_progress", created_at: "2026-12-01T08:00:00Z", items_total_santim: 9_500_00, delivery_total_santim: 0, grand_total_santim: 9_500_00, address: {}, is_guest: false, seller_orders: [part("confirmed", 9_000_00), part("declined", 500_00)] };
    answers["/api/v1/me/orders"] = [order];
    answers["/api/v1/me/orders/{order_id}"] = order;
    for (const page of [OrdersPage, OrderPage]) {
      const shown = words(await draw(page));
      expect(shown).toMatch(/Total ETB 9,000(\||$)/);
      expect(shown).not.toContain("Total ETB 9,500");
    }
  });

  it("show a shop's sales of the month where the number for them leads, and say when a bill has paused the shop", async () => {
    answers[`${SHOP}/summary`] = { ...(answers[`${SHOP}/summary`] as object), orders_paused_since: "2026-12-20T08:00:00Z", sales: { completed: 7, value_santim: 12_345_00 } };
    const overview = await draw(OverviewPage);
    // The tiles say the number first; the page it leads to, whose it is.
    expect(words(overview)).toContain(`ETB 12,345|${s.salesMonth}|December 2026, completed: 7`);
    expect(overview).toContain("new orders are paused since 20 Dec 2026");
    expect(words(await draw(PerformancePage))).toContain(`${s.salesMonth}|ETB 12,345|December 2026, completed: 7`);
    delete answers[`${SHOP}/summary`];
    for (const page of [OverviewPage, PerformancePage]) expect(await draw(page)).toContain(en.apiErrors.server_unavailable);
  });

  it("hold every message the API lists on the page of messages, and on the page with everything the newest, with the way to the rest", async () => {
    answers["/api/v1/me/notifications"] = Array.from({ length: 13 }, (_, index) => ({ id: `n${index}`, template: "no_such_template", params: {}, created_at: "2026-12-20T09:00:00Z", read_at: null }));
    const shown = (html: string) => html.slice(html.indexOf('aria-labelledby="messages"')).split("</section>")[0]!;
    const all = shown(await draw(AccountPage));
    expect(all.split(/<li[ >]/)).toHaveLength(11);
    expect(links(all)).toEqual([["/en/account?show=messages", "Older messages (3)"]]);
    const own = shown(await draw(AccountPage, { show: "messages" }));
    expect(own.split(/<li[ >]/)).toHaveLength(14);
    expect(words(own)).toContain("Older messages (3)");
    expect(links(own)).toEqual([]);
  });

  it("lead from a whole message to what it is about, and make no link of one that leads nowhere", async () => {
    const message = (id: string, template: string, params: object, read_at: string | null) => ({ id, template, params, created_at: "2026-12-20T09:00:00Z", read_at });
    answers["/api/v1/me/notifications"] = [message("a", "order.delivered", { order_code: "MX-A", order_id: ID }, null), message("b", "no_such_template", {}, "2026-12-20T10:00:00Z")];
    const html = await draw(AccountPage, { show: "messages" });
    const about = links(html).filter(([href]) => href === `/en/orders/${ID}`);
    expect(about).toEqual([[`/en/orders/${ID}`, `${a.unread}| Order MX-A was handed over to you.|20 Dec 2026, 12:00`]]);
    const [, first, second] = html.slice(html.indexOf('aria-labelledby="messages"')).split(/<li[ >]/);
    expect(first).toContain("border-highland");
    expect(second).toContain(en.notifications.unknown);
    expect(second).not.toContain("<a ");
  });

  it("stand the name of every part above its cards, and lead on to help like every other place", async () => {
    const html = await draw(AccountPage);
    for (const part of ["profile", "addresses", "messages", "language", "account-help"]) {
      expect(html, part).toMatch(new RegExp(`<section aria-labelledby="${part}" class="space-y-3">(<div [^>]*>)?<h2 id="${part}"`));
    }
    expect(links(await draw(AccountPage, { show: "help" })).slice(1)).toEqual([["/en/help", a.helpAnswers], ["/en/help#help-contact", a.helpContact], ["/en/hidden", en.hidden.title], ["/en/delete-account", en.leaving.accountLink]]);
  });

  it("count every unread message, not only the newest that are listed", async () => {
    me.unread_notifications = 73;
    expect(await draw(AccountPage, { show: "menu" })).toContain("73 new");
    expect(asked).not.toContain("/api/v1/me/notifications");
  });
});

describe("a shop's screens, by who asks and how the shop stands", () => {
  const heading = (html: string) => /<h1 [^>]*>(.*?)<\/h1>/.exec(html)?.[1];
  const frame = ({ params }: { params: never }) => SellerLayout({ params, children: "THE SHOP'S PAGE" });

  /** Screens that ask first whether they open, so that nobody fills in a form for nothing. */
  const GATED: [string, unknown, string, boolean][] = [
    ["an offer to add", NewOfferPage, "manage_offers", true],
    ["a product to suggest", ProposePage, "propose_products", true],
    ["a listing to add", NewListingPage, "manage_offers", true],
    ["the offers", OffersPage, "manage_offers", false],
    ["the listings", ListingsPage, "manage_offers", false],
    ["one listing", ListingPage, "manage_offers", false],
    ["the shop's page settings", StorePage, "edit_store", false],
  ];
  it.each(GATED)("open only for a role that may use them, and what adds something only while the shop is active: %s", async (_name, page, capability, adds) => {
    answers["/api/v1/catalog/categories"] = [];
    answers["/api/v1/catalog/brands"] = [];
    answers[`${SHOP}/listings/{product_id}`] = 404;
    answers[`${SHOP}/store`] = 404;
    me.sellers = [shop({ capabilities: OWNER.filter((one) => one !== capability) })];
    const refused = await draw(page);
    expect(heading(refused)).toBe(en.apiErrors.permission_denied);
    expect(links(refused)).toEqual([[`/en/seller/${ID}`, s.navHome]]);
    expect(asked).toEqual([]);
    for (const status of ["applied", "suspended"]) {
      me.sellers = [shop({ status })];
      const shown = await draw(page).catch(() => "ASKED THE API");
      if (adds) expect(heading(shown), status).toBe(s.addWhenActive);
      else expect(heading(shown), status).not.toBe(s.addWhenActive);
    }
    me.sellers = [shop()];
    const opened = await draw(page).catch(() => "ASKED THE API");
    for (const no of [en.apiErrors.permission_denied, s.addWhenActive]) expect(opened).not.toContain(no);
  });

  it("offer no button to add something while the shop may not, and say why", async () => {
    for (const page of [OffersPage, ListingsPage]) {
      const ways = async () => links(await draw(page)).map(([href]) => href).filter((href) => /\/new$/.test(href!));
      me.sellers = [shop()];
      expect((await ways()).length).toBeGreaterThan(0);
      expect(await draw(page)).not.toContain(s.addWhenActive);
      me.sellers = [shop({ status: "suspended" })];
      expect(await ways()).toEqual([]);
      expect(await draw(page)).toContain(s.addWhenActive);
    }
  });

  it("carry the shop's own name in the bar above them, which leads to its overview", async () => {
    const bar = async () => /<header .*?<\/header>/.exec(await draw(frame))![0];
    me.sellers = [shop({ trade_name: "Hana Phones" })];
    expect(links(await bar())).toContainEqual([`/en/seller/${ID}`, "Hana Phones"]);
    // A closed shop has no overview any more: its name leads nowhere.
    me.sellers = [shop({ trade_name: "Hana Phones", status: "closed" })];
    const closed = await bar();
    expect(words(closed)).toContain("Hana Phones");
    expect(links(closed).map(([href]) => href)).not.toContain(`/en/seller/${ID}`);
  });

  it("offer to suggest a product only to who may", async () => {
    const suggest = `/en/seller/${ID}/offers/propose`;
    expect(await draw(NewOfferPage)).toContain(`href="${suggest}"`);
    me.sellers = [shop({ capabilities: ["manage_offers"] })];
    expect(await draw(NewOfferPage)).not.toContain(suggest);
  });

  it(`say of a closed shop, and of an application ${BRAND} refused, what became of it and what to do next`, async () => {
    const note = "The licence cannot be read.";
    me.sellers = [shop({ status: "closed", review_state: "rejected", review_note: note })];
    const refused = await draw(frame);
    expect(heading(refused)).toBe(en.notifications.seller_application_rejected);
    expect(refused).toContain(`${BRAND}'s note: ${note}`);
    const again = ["/en/seller", a.becomeSeller];
    expect(links(refused)).toEqual(expect.arrayContaining([again, ["/en/help", en.menu.help]]));
    // The account leads to what became of it, and to a new application.
    const account = links(await draw(AccountPage, { show: "menu" })).map(([href]) => href);
    expect(account.filter((href) => href!.startsWith("/en/seller"))).toEqual([`/en/seller/${ID}`, "/en/seller"]);

    me.sellers = [shop({ status: "closed" })];
    const closed = await draw(frame);
    expect(heading(closed)).toBe(en.apiErrors.seller_closed);
    expect(closed).not.toContain(`${BRAND}'s note`);
    expect(links(closed)).toContainEqual(again);

    // Whoever has another shop that is open is not asked to open one more.
    me.sellers = [shop({ status: "closed" }), shop({ seller_id: ID.replace(/1$/, "2") })];
    expect(links(await draw(frame))).not.toContainEqual(again);
    for (const html of [refused, closed]) expect(html).not.toContain("THE SHOP'S PAGE");
    me.sellers = [shop()];
    expect(await draw(frame)).toContain("THE SHOP'S PAGE");
  });

  it("tell a suspended shop so on its first screen, whom to ask, and offer it nothing to add", async () => {
    answers[SHOP] = { ...(answers[SHOP] as object), status: "suspended" };
    const html = await draw(OverviewPage);
    expect(html).toMatch(new RegExp(String.raw`role="alert"[^>]*><p>Your shop is suspended\. Contact ${BRAND}\.</p>`));
    const all = links(html).map(([href]) => href);
    expect(all).toContain("/en/help#help-contact");
    expect(all).toContain(`/en/seller/${ID}/orders?tab=placed`);
    for (const adding of ["listings/new", "offers/new"]) expect(all).not.toContain(`/en/seller/${ID}/${adding}`);
  });

  it("show an applicant what is missing first, and no numbers of a shop that has no orders yet", async () => {
    answers[SHOP] = { ...(answers[SHOP] as object), status: "applied", review_state: "draft", missing: ["payout_account"] };
    answers[`${SHOP}/documents`] = [];
    answers[`${SHOP}/payout-accounts`] = [];
    answers[`${SHOP}/legal`] = { town: STANDS, place_name: null, legal_name: "Hana Trading PLC", trade_name: "Hana Phones", tin: null, licence_number: null, contact_phone: "+251911000000", shop_address: "Bole" };
    const html = await draw(OverviewPage);
    expect(html).toContain(en.seller.payoutTitle);
    for (const no of [s.newOrders, s.salesMonth, s.quickTitle]) expect(html).not.toContain(no);
    expect(html).toContain(`>${s.submit}</button>`);
  });

  it(`tell every member that ${BRAND} paused the shop's orders, and why only to who may see the bills`, async () => {
    answers[`${SHOP}/summary`] = { ...(answers[`${SHOP}/summary`] as object), orders_paused_since: "2026-12-20T08:00:00Z" };
    const told = async (capabilities: string[]) => {
      answers[SHOP] = { ...(answers[SHOP] as object), capabilities };
      const html = await draw(OverviewPage);
      return [s.ordersPaused, s.ordersPausedMember].map((one) => html.includes(one.replace("{date}", "20 Dec 2026")));
    };
    expect(await told(OWNER)).toEqual([true, false]);
    expect(await told(["handle_orders"])).toEqual([false, true]);
  });

  it("name above the newest orders the one whose answer is due first, where another stands on top", async () => {
    const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
    const order = (n: number) => ({ id: id(n), order_code: `MX-${n}`, status: "placed", placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method: "digital", total_santim: 100, estimated_fee_santim: 0, items: [] });
    answers[`${SHOP}/orders`] = [order(3), order(2)];
    const due = (n: number) => { answers[`${SHOP}/summary`] = { ...(answers[`${SHOP}/summary`] as object), orders: { new: 3, answer_first: { seller_order_id: id(n), order_code: `MX-${n}`, answer_by: "2026-12-01T09:10:00Z" }, to_prepare: 0 } }; };
    due(1);
    const urgent = links(await draw(SellerOrdersPage)).find(([, text]) => text!.startsWith("Answer this one first: MX-1|"));
    expect(urgent?.[0]).toBe(`/en/seller/${ID}/orders/${id(1)}`);
    due(3);
    expect(await draw(SellerOrdersPage)).not.toContain("Answer this one first");
    // It is no order of the other lists.
    due(1);
    answers[`${SHOP}/orders`] = [];
    for (const tab of ["confirmed", "ready", "all"]) expect(await draw(SellerOrdersPage, { tab }), tab).not.toContain("Answer this one first");
  });

  it("never say that a shop receives money for an order that came to nothing", async () => {
    const order = (status: string) => ({ id: ID, order_code: "MX-A", status, placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method: "seller_rider", delivery_area: { area_name_en: "Bole Atlas" }, total_santim: 120_00, items_total_santim: 100_00, delivery_fee_santim: 20_00, estimated_fee_santim: 0, items: [], events: [], buyer: null, problem: null, closed_reason: null, has_gate_photo: false, shipment: {} });
    for (const [status, receives] of [["placed", true], ["ready", true], ["completed", true], ["cancelled", false], ["declined", false], ["expired", false], ["returned", false], ["refunded", false]] as const) {
      answers[`${SHOP}/orders`] = [order(status)];
      answers[`${SHOP}/orders/{seller_order_id}`] = order(status);
      expect((await draw(SellerOrdersPage, { tab: "all" })).includes("You receive"), `the list: ${status}`).toBe(receives);
      // Before it accepts, the shop reads the same in the words about the fee.
      expect((await draw(SellerOrderPage)).includes("You receive ETB 120"), `the order: ${status}`).toBe(receives);
    }
    // Completed first, then refunded or brought back: MarkX took its fee back, and nothing is left of the sale.
    for (const [fee_status, receives] of [["charged", "You receive ETB 117"], ["reversed", null]] as const) {
      const sold = { ...order("completed"), fee_status, fee_santim: 3_00, fee_rate_bps: 300 };
      answers[`${SHOP}/orders`] = [sold];
      answers[`${SHOP}/orders/{seller_order_id}`] = sold;
      for (const html of [await draw(SellerOrdersPage, { tab: "all" }), await draw(SellerOrderPage)]) expect(/You receive ETB [\d.,]+/.exec(html)?.[0] ?? null, fee_status).toBe(receives);
    }
  });

  it("speak to the shop, not to the buyer, about the last step of an order", async () => {
    const order = (delivery_method: string) => ({ id: ID, order_code: "MX-A", status: "confirmed", placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method, delivery_area: {}, total_santim: 100, items_total_santim: 100, delivery_fee_santim: 0, estimated_fee_santim: 0, items: [], events: [], buyer: null, problem: null, closed_reason: null, has_gate_photo: false, shipment: {} });
    answers[`${SHOP}/orders/{seller_order_id}`] = order("seller_rider");
    const carried = words(await draw(SellerOrderPage));
    expect(carried).toContain(`|${s.stepReceived}|`);
    expect(carried).not.toContain(en.steps.received);
    answers[`${SHOP}/orders/{seller_order_id}`] = order("digital");
    const digital = words(await draw(SellerOrderPage));
    expect(digital).toContain(`|${s.stepReleased}|`);
    expect(digital).not.toContain(en.steps.paid_and_yours);
  });

  it("say with whom goods for another town go and on which day, and have no rider's link for a bus (D-180)", async () => {
    const sent = (delivery_method: string, shipment: object) => ({ id: ID, order_code: "MX-A", status: "out_for_delivery", placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method, delivery_area: { town_name_en: "Mekelle", town_has_areas: false }, total_santim: 100, items_total_santim: 100, delivery_fee_santim: 0, estimated_fee_santim: 0, items: [], events: [], buyer: null, problem: null, closed_reason: null, has_gate_photo: false, handover_attempts_left: 5, shipment: { to_other_town: true, arrives_on: "2027-01-14", ...shipment } });
    answers[`${SHOP}/orders/{seller_order_id}/rider-link`] = { state: "open", url: "https://markx.example/r#x", words: "", opened_at: null, expires_at: "2027-01-15T09:00:00Z" };
    answers[`${SHOP}/orders/{seller_order_id}`] = sent("transport", { courier_name: "Selam Bus", courier_phone: "0115548800" });
    const bus = words(await draw(SellerOrderPage));
    expect(bus).toContain("With Selam Bus, 0115548800. It should arrive on 14 Jan 2027.");
    expect(bus).not.toContain(en.riderLink.title);
    answers[`${SHOP}/orders/{seller_order_id}`] = sent("seller_rider", { rider_name: "Kebede", rider_phone: "0911222333" });
    const driver = words(await draw(SellerOrderPage));
    expect(driver).toContain("With Kebede, 0911222333. It should arrive on 14 Jan 2027.");
    expect(driver).toContain(en.riderLink.title);
  });

  it("tell the shop that it refunded the buyer, and the buyer that the shop refunded them", async () => {
    const problem = { stage: "done", wish: "unknown", goods: [], offer: null, answer_due_at: "2026-12-04T09:00:00Z", decision_due_at: "2026-12-06T09:00:00Z", settled_by: null, do_by: null, said_done_at: null, done_by: null, staff_why: null, problem_type: "damaged", description: "WHAT", status: "resolved", decision: "seller_refunded", messages: [], created_at: "2026-12-02T09:00:00Z" };
    const events = [{ to_status: "refunded", occurred_at: "2026-12-03T09:00:00Z", reason: "seller_refunded" }];
    const part = { id: ID, order_code: "MX-A", status: "refunded", placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method: "seller_rider", delivery_area: {}, total_santim: 100, items_total_santim: 100, delivery_fee_santim: 0, estimated_fee_santim: 0, items: [], events, buyer: null, problem, closed_reason: "seller_refunded", has_gate_photo: false, shipment: {} };
    answers[`${SHOP}/orders/{seller_order_id}`] = part;
    answers[`${SHOP}/orders/{seller_order_id}/problem/photos`] = [];
    const shops = await draw(SellerOrderPage);
    // Why it ended, the decision, and the history.
    expect(shops.split(s.decisionRefunded)).toHaveLength(4);
    expect(shops).not.toContain(en.decision.seller_refunded);
    answers["/api/v1/me/orders/{order_id}"] = { id: ID, code: "MX-A", created_at: "2026-12-01T09:00:00Z", grand_total_santim: 100, is_digital: false, seller_orders: [{ ...part, store_slug: "a", store_name: "A", payment_method: "cod_cash", shipment: {} }] };
    answers["/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/photos"] = [];
    const buyers = await draw(OrderPage);
    expect(buyers).toContain(en.decision.seller_refunded);
    expect(buyers).not.toContain(s.decisionRefunded);
  });

  it("offer to take each member off the team but the owner, to leave it to whoever is no owner, and say nothing of a change before there was one", async () => {
    const member = (id: string, role: string) => ({ id, user_id: id === "me" ? me.id : id, name: id, phone: "+251911000777", role, created_at: "2026-12-01T09:00:00Z", can_invite: false });
    const offered = async (members: object[]) => {
      answers[`${SHOP}/members`] = members;
      const rows = (await draw(TeamPage)).split("<li ").slice(1);
      expect(rows.join("")).not.toContain(s.memberBack);
      return rows.map((row) => [words(`<li ${row}`).split("|")[0], [s.memberRemove, s.leave].filter((way) => row.includes(`>${way}</button>`))]);
    };
    expect(await offered([member("me", "owner"), member("Abel", "manager"), member("Sara", "manager")])).toEqual([[`me · ${s.memberYou}`, []], ["Abel", [s.memberRemove]], ["Sara", [s.memberRemove]]]);
    // As a manager sees it.
    expect(await offered([member("Hana", "owner"), member("me", "manager"), member("Sara", "manager")])).toEqual([["Hana", []], [`me · ${s.memberYou}`, [s.leave]], ["Sara", [s.memberRemove]]]);
    // Whoever has left reads it in their account, once.
    expect(await draw(AccountPage, { show: "menu" })).not.toContain("You have left");
    tellNextPage("left-shop", "Hana Phones");
    expect(await draw(AccountPage, { show: "menu" })).toContain(fill(s.left, { name: "Hana Phones" }));
    tellNextPage(null);
  });

  it("let the shop choose its web address until it is approved, and then only read it", async () => {
    answers[`${SHOP}/store`] = { name: "Hana Phones", slug: "hana-phones", description: "", working_hours: "", areas_served: [], return_policy: "", telegram_channel: null, logo_url: null };
    const typed = async (status: string) => { me.sellers = [shop({ status })]; const html = await draw(StorePage); return [html.includes('name="slug"'), words(html).includes(`${s.storeLink}|hana-phones|${en.apiErrors.store_slug_locked}`)]; };
    expect(await typed("applied")).toEqual([true, false]);
    for (const status of ["active", "suspended"]) expect(await typed(status), status).toEqual([false, true]);
  });

  it("say in red what is overdue, and on the page of bills what several of them come to", async () => {
    const summary = answers[`${SHOP}/summary`] as { fees: object };
    const owe = (over: object) => { answers[`${SHOP}/summary`] = { ...summary, fees: { ...summary.fees, bills_to_pay: 1, to_pay_santim: 1_026_00, due_at: "2099-01-05T09:00:00Z", founding_free_until: null, ...over } }; };
    const tile = async () => /<a [^>]*href="[^"]*\/bills"[^>]*>(?:(?!<\/a>).)*price.*?<\/a>/.exec(await draw(OverviewPage))![0];
    const colours = (html: string) => [/(?<!hover:)border-(clay|highland|line)/.exec(html)![1], /class="price [^"]*text-(clay|highland)/.exec(html)?.[1]];
    owe({});
    expect(colours(await tile())).toEqual(["highland", "highland"]);
    expect(await draw(BillsPage)).not.toContain(s.toPayTogether);
    owe({ due_at: "2026-12-05T09:00:00Z", bills_to_pay: 2, to_pay_santim: 1_626_00 });
    const late = await tile();
    expect(colours(late)).toEqual(["clay", "clay"]);
    expect(words(late)).toContain(`ETB 1,626|${s.feesAndBills}|${s.billStage_overdue}|`);
    expect(words(await draw(BillsPage))).toContain(`${s.toPayTogether}|ETB 1,626|2 bills, the first by 5 Dec 2026|`);
    owe({ bills_to_pay: 0, to_pay_santim: 0, due_at: null });
    expect(colours(await tile())).toEqual(["line", undefined]);
  });

  it("call each screen of the shop by one name, wherever a page leads to it", async () => {
    const overview = await draw(OverviewPage);
    for (const [path, name] of [["bills", s.navBills], ["orders", s.navOrders], ["offers/new", s.navAddOffer]] as const) {
      const names = links(overview).filter(([href]) => href === `/en/seller/${ID}/${path}`).map(([, text]) => text!);
      expect(names, path).toContain(name);
      // A tile says its number first, and what it counts.
      expect(names.filter((text) => text !== name && !text.includes("|")), path).toEqual([]);
    }
  });

  it("say in the title of an address's gate photo whether there is one, and unfold it only on the page with everything", async () => {
    const address = (id: string, url: string | null) => ({ id, recipient_name: id, phone: "+251911000777", area_name_en: "Bole Atlas", area_name_am: "", landmark: "L", driver_notes: null, zone_id: "z", delivery_area_id: "d", gate_photo_url: url });
    answers["/api/v1/me/addresses"] = [address("a", null), address("b", "/photo")];
    const gates = async (query: Record<string, string>) => [...(await draw(AccountPage, query)).matchAll(/<details ([^>]*)><summary[^>]*>(.*?)<\/summary>/g)].map(([, how, title]) => [words(title!).replace(/\|.*$/, ""), how!.includes("open")]).filter(([title]) => [a.gateTitle, a.gateThere].includes(String(title)));
    expect(await gates({})).toEqual([[a.gateTitle, true], [a.gateThere, true]]);
    expect(await gates({ show: "addresses" })).toEqual([[a.gateTitle, false], [a.gateThere, false]]);
  });

  it("show this month's fee, which no bill has yet, above the bills, and say so when it could not be read", async () => {
    const summary = answers[`${SHOP}/summary`] as { fees: object };
    answers[`${SHOP}/summary`] = { ...summary, fees: { ...summary.fees, month_santim: 370_00 } };
    expect(words(await draw(BillsPage))).toContain(`December 2026|ETB 370|${s.feesMonthNote}`);
    delete answers[`${SHOP}/summary`];
    const without = await draw(BillsPage);
    expect(without).toContain(en.apiErrors.server_unavailable);
    expect(without).toContain(s.billsNone);
  });

  it("lead from the phone's bar to all the others too, and mark that place while one of them is open", () => {
    const base = "/en";
    const item = (href: string, primary: boolean) => ({ href: `${base}${href}`, label: href || "home", icon: "M0 0", primary });
    const bar = (...items: ReturnType<typeof item>[]) =>
      [...renderToStaticMarkup(createElement(SellerNav, { items, label: "L", more: "MORE", place: "bar" })).matchAll(/<a ([^>]*)>(.*?)<\/a>/g)].map(([, attributes, inside]) => [/href="([^"]*)"/.exec(attributes!)?.[1], words(inside!), attributes!.includes("aria-current")]);
    // The page that is open is /en/account (above).
    expect(bar(item("", true), item("/orders", true), item("/account", false))).toEqual([["/en", "home", false], ["/en/orders", "/orders", false], ["/en#screens", "MORE", true]]);
    expect(bar(item("", true), item("/account", true))).toEqual([["/en", "home", false], ["/en/account", "/account", true]]);
    // Nothing but the overview: no bar at all.
    expect(bar(item("", true))).toEqual([]);
  });

  it("mark in the list beside a shop's page the screen it belongs to, and say so to a screen reader", () => {
    const home = `/en/seller/${ID}`;
    const items = [["", "Overview"], ["/orders", "Orders"], ["/offers", "Offers"], ["/listings", "My listings"]].map(([href, label]) => ({ href: `${home}${href}`, label: label!, icon: "M0 0", primary: true }));
    const outside = [{ href: "/en/s/hana-phones", label: "Shop page", icon: "M0 0", primary: false }, { href: "/en", label: "Storefront", icon: "M0 0", primary: false }];
    const marked = (path: string) => {
      open.path = path;
      return [...renderToStaticMarkup(createElement(SellerNav, { items: [...items, ...outside], label: "L", more: "MORE", place: "side" })).matchAll(/<a ([^>]*)>(.*?)<\/a>/g)]
        .flatMap(([, attributes, inside]) => { const how = /aria-current="([^"]*)"/.exec(attributes!)?.[1]; return how ? [[words(inside!), how]] : []; });
    };
    expect(marked(home)).toEqual([["Overview", "page"]]);
    expect(marked(`${home}/orders`)).toEqual([["Orders", "page"]]);
    expect(marked(`${home}/orders/${ID}`)).toEqual([["Orders", "true"]]);
    expect(marked(`${home}/listings/new`)).toEqual([["My listings", "true"]]);
    // On no list: nothing is marked, and never the overview or the storefront.
    expect(marked(`${home}/photos/${ID}`)).toEqual([]);
  });
});

describe("a shop's screens while it may not trade, and what waits for it", () => {
  const button = (html: string, name: string) => html.includes(`>${name}</button>`);
  const fields = (html: string) => [...html.matchAll(/<(?:input|textarea|select) [^>]*name="([^"]*)"/g)].map(([, name]) => name);
  const offer = (over: object = {}) => ({ id: "o", product_id: ID, product_name: "Galaxy A16", unit: "piece", most_per_order: null, variant_label: "", condition: "new", status: "active", price_santim: 9_000_00, on_hand: 4, reserved: 1, available: 3, on_the_way: 0, is_low_stock: false, needs_confirmation: true, price_confirmed_at: "2026-12-20T09:00:00Z", is_own_listing: false, digital_delivery: null, made_to_order_days: null, thumb_url: "/galaxy.webp", ...over });
  const photo = (status: string) => ({ id: status, status, position: 0, thumb_url: status === "ready" ? "/p.webp" : null, main_url: null, created_at: "2026-12-20T09:00:00Z", removed_reason: null, failure_reason: null });
  const listing = (over: object = {}) => ({ product_id: ID, title: "Blue vase", unit: "piece", most_per_order: null, title_en: "Blue vase", title_am: "Blue vase", description_en: "", description_am: "", slug: "blue-vase", category_name: "Home", price_santim: 500_00, available: 3, made_to_order_days: null, digital_delivery: null, handmade: false, thumb_url: null, status: "approved", offer_status: "active", removed_by_staff: false, shown_to_buyers: true, photos: [photo("ready")], ...over });
  const order = (over: object = {}) => ({ id: ID, order_code: "MX-A", status: "placed", placed_at: "2026-12-01T09:00:00Z", response_deadline: "2026-12-01T09:30:00Z", delivery_method: "seller_rider", delivery_area: { area_name_en: "Bole Atlas" }, total_santim: 100, items_total_santim: 100, delivery_fee_santim: 0, estimated_fee_santim: 0, items: [], events: [], buyer: null, problem: null, closed_reason: null, has_gate_photo: false, handover_attempts_left: 5, shipment: {}, ...over });
  const problem = (over: object = {}) => ({ stage: "shop", wish: "unknown", goods: [], offer: null, piece_left: true, answer_due_at: "2026-12-04T09:00:00Z", decision_due_at: "2026-12-06T09:00:00Z", settled_by: null, do_by: null, said_done_at: null, done_by: null, staff_why: null, problem_type: "damaged", description: "A scratch on the screen", status: "open", decision: null, messages: [], created_at: "2026-12-02T09:00:00Z", ...over });
  const suspended = () => { me.sellers = [shop({ status: "suspended" })]; answers[SHOP] = { ...(answers[SHOP] as object), status: "suspended" }; };

  it("lead an applicant to the overview, which says how the application stands, and a shop that trades to its orders", async () => {
    for (const [status, leads] of [["applied", ""], ["active", "/orders"], ["suspended", "/orders"]] as const) {
      me.sellers = [shop({ status })];
      expect(await sentTo(SellerEntry, {}), status).toBe(`NEXT_REDIRECT replace /en/seller/${ID}${leads}`);
    }
  });

  it("show the offers of a shop that trades with a photo, a price to change and one button for all of them", async () => {
    answers[`${SHOP}/offers`] = [offer()];
    const html = await draw(OffersPage);
    expect(html).toContain('src="/galaxy.webp"');
    for (const name of ["price", "stock"]) expect(html, name).toMatch(new RegExp(`<input (?=[^>]*name="${name}")[^>]*required=""`));
    for (const words of [s.checkIn, s.save, s.pause]) expect(button(html, words), words).toBe(true);
    expect(html).not.toContain(s.offersHidden);
    // The last piece is low, and none is sold out (D-191).
    answers[`${SHOP}/offers`] = [offer({ available: 1, is_low_stock: true })];
    expect(await draw(OffersPage)).toContain(`>${s.lowStock}<`);
    answers[`${SHOP}/offers`] = [offer({ available: 0, is_low_stock: true })];
    const none = await draw(OffersPage);
    expect([none.includes(`>${s.soldOut}<`), none.includes(`>${s.lowStock}<`)]).toEqual([true, false]);
    // Nothing to confirm where there is nothing.
    answers[`${SHOP}/offers`] = [];
    expect(button(await draw(OffersPage), s.checkIn)).toBe(false);
  });

  it("only show the offers of a shop that is not active: nothing the API would refuse stands beside them", async () => {
    suspended();
    answers[`${SHOP}/offers`] = [offer(), offer({ id: "p", product_name: "A poem", digital_delivery: "file" })];
    const html = await draw(OffersPage);
    expect(html).toContain(s.offersHidden);
    expect(words(html)).toContain(`${l.hidden}|ETB 9,000|`);
    expect(words(html)).toContain("In the shop 4 · kept for orders 1 · free to sell 3");
    expect(html).not.toMatch(/<(input|button|form)[ >]/);
    expect(html).not.toContain(s.needsConfirmation);
    expect(links(html)).toContainEqual([`/en/seller/${ID}/photos/${ID}`, s.photosLink]);
    // With no offers yet it is told when it can add some.
    answers[`${SHOP}/offers`] = [];
    expect(await draw(OffersPage)).toContain(s.addWhenActive);
    const overview = await draw(OverviewPage);
    expect(overview).toContain(s.offersHidden);
    expect(overview).not.toContain("0 live");
  });

  it("only show such a shop's listings and photos, and let it take a photo down", async () => {
    answers[`${SHOP}/listings`] = [listing()];
    answers[`${SHOP}/listings/{product_id}`] = listing({ photos: [photo("ready"), photo("processing")] });
    answers[`${SHOP}/products/{product_id}/photos`] = [photo("ready")];
    const pages = async () => [await draw(ListingsPage), await draw(ListingPage), await draw(PhotosPage)] as const;
    const open = await pages();
    for (const html of open) expect(html).not.toContain(s.offersHidden);
    expect([button(open[1], l.save), button(open[1], l.addPhoto), button(open[1], l.end), button(open[1], l.removePhoto)]).toEqual([true, true, true, true]);
    expect([button(open[2], s.photoUpload), button(open[2], s.photoWithdraw)]).toEqual([true, true]);
    expect(photoAsks.splice(0)).toEqual([false]);
    suspended();
    const shut = await pages();
    // It could not add another one: the photo goes only after a question.
    expect(photoAsks.splice(0)).toEqual([true]);
    for (const html of shut.slice(0, 2)) expect(html).toContain(s.offersHidden);
    // Of the photos not everything is shut: the page says what is, and what is not.
    expect(shut[2]).toContain(s.photosOnlyDown);
    expect(shut[2]).not.toContain(s.offersHidden);
    expect(shut[1]).not.toMatch(/<(input|button|form)[ >]/);
    expect([button(shut[2], s.photoUpload), button(shut[2], s.photoWithdraw)]).toEqual([false, true]);
    // The whole card of a listing leads to it.
    expect(links(open[0])).toContainEqual([`/en/seller/${ID}/listings/${ID}`, `Blue vase|ETB 500 · ${l.inStock.replace("{count}", "3")}|${l.live}`]);
  });

  it("say of a new listing that its photos are still being prepared, and that buyers do not see it only where that is so", async () => {
    const says = async (over: object) => {
      answers[`${SHOP}/listings/{product_id}`] = listing({ shown_to_buyers: false, ...over });
      const html = await draw(ListingPage, { created: "1" });
      return [l.publishedSoon, l.preparing, l.hidden].map((text) => html.includes(text));
    };
    expect(await says({ photos: [photo("processing")] })).toEqual([true, true, false]);
    expect(await says({ photos: [photo("ready")], shown_to_buyers: true })).toEqual([false, false, false]);
    // A photo that could not be used is no photo that is on its way.
    expect(await says({ photos: [photo("failed")] })).toEqual([false, false, true]);
  });

  it("say of a listing that had arrived although its answer was lost, that it is the one that was sent then", async () => {
    answers[`${SHOP}/listings/{product_id}`] = listing({ photos: [photo("ready")] });
    const says = async (query: Record<string, string>) => { const html = await draw(ListingPage, query); return [html.includes(l.published), html.includes(l.arrivedBefore)]; };
    expect(await says({})).toEqual([false, false]);
    expect(await says({ created: "1" })).toEqual([true, false]);
    expect(await says({ created: "before" })).toEqual([false, true]);
    // Which one it is, MarkX says by the number of the form (D-147, `test_d147_one_sitting.py`:
    // whatever else was changed, never another product, and never another shop's). The page
    // says "it had arrived" of the same words and price alone; of others it asks.
    const made = { title_en: "Blue vase", title_am: "Blue vase", description_en: "Clay.", description_am: "Clay.", price_santim: 500_00 };
    const sent = { title_en: "Blue vase", title_am: null, description_en: "Clay.", description_am: null, price_santim: 500_00 };
    const same = (over: object) => isAsSent({ ...sent, ...over } as never, made);
    expect(same({})).toBe(true);
    expect(same({ title_en: "Red vase" })).toBe(false);
    expect(same({ price_santim: 400_00 })).toBe(false);
    expect(same({ title_am: "ሰማያዊ ማስቀመጫ" })).toBe(false);
    expect(same({ description_en: "Glass." })).toBe(false);
    // In Amharic only it stands in both languages (D-147).
    expect(isAsSent({ ...sent, title_en: null, title_am: "ማስቀመጫ" } as never, { ...made, title_en: "ማስቀመጫ", title_am: "ማስቀመጫ" })).toBe(true);
  });

  it("let a shop that is not active decline an order, not accept it, and say why", async () => {
    answers[`${SHOP}/orders/{seller_order_id}`] = order();
    const buttons = async () => { const html = await draw(SellerOrderPage); return [button(html, s.confirm), button(html, s.decline), html.includes(en.apiErrors.seller_not_active)]; };
    expect(await buttons()).toEqual([true, true, false]);
    suspended();
    expect(await buttons()).toEqual([false, true, true]);
  });

  it("say the fee of an order before it is accepted, and what is the same for every order after the button", async () => {
    const at = async (over: object) => {
      answers[`${SHOP}/orders/{seller_order_id}`] = order({ total_santim: 1_000_00, items_total_santim: 1_000_00, fee_rate_bps: 300, ...over });
      const html = await draw(SellerOrderPage);
      return [`${BRAND}'s fee is ETB`, `>${s.confirm}<`, s.feeBilledMonthly, "never more than ETB 500"].map((text) => html.indexOf(text));
    };
    const [fee, accept, monthly, cap] = await at({ estimated_fee_santim: 30_00, fee_cap_santim: 500_00 });
    expect([fee! > 0, accept! > fee!, cap! > accept!, monthly! > cap!]).toEqual([true, true, true, true]);
    // A founding shop, whose words are the longest.
    const founding = await at({ estimated_fee_santim: 0, fee_free_until: "2027-03-09T21:00:00Z", fee_after_free_santim: 30_00 });
    expect([founding[0]! > 0, founding[1]! > founding[0]!, founding[2]! > founding[1]!, founding[3]]).toEqual([true, true, true, -1]);
    // Once it is accepted there is nothing to weigh up any more.
    expect((await at({ status: "confirmed", estimated_fee_santim: 30_00, fee_cap_santim: 500_00 })).slice(1)).toEqual([-1, -1, -1]);
  });

  it("say what the buyer asked for with an item before the order is accepted, not only among the items further down", async () => {
    const item = { id: "i", unit: "piece", quantity: 1, title: "Leather wallet", variant_label: "", line_total_santim: 100, thumb_url: null, made_to_order_days: 5, digital_delivery: null, buyer_note: "Brown, the letters S.B." };
    const note = fill(s.buyerNote, { note: item.buyer_note });
    const says = async (status: string) => {
      answers[`${SHOP}/orders/{seller_order_id}`] = order({ status, items: [{ ...item, id: "j", title: "Belt", buyer_note: null }, item] });
      const html = await draw(SellerOrderPage);
      return { times: html.split(note).length - 1, first: words(html.slice(0, html.indexOf(note))).split("|").at(-1), before: html.indexOf(note) < html.indexOf(`>${s.confirm}<`) };
    };
    expect(await says("placed")).toEqual({ times: 2, first: "Leather wallet", before: true });
    // Once the shop has answered, the note stands with its item alone.
    expect((await says("confirmed")).times).toBe(1);
  });

  it("put a buyer's problem that waits for the shop above everything else on the order, with the answer under it", async () => {
    answers[`${SHOP}/orders/{seller_order_id}/problem/photos`] = [];
    const at = async (over: object) => {
      answers[`${SHOP}/orders/{seller_order_id}`] = order({ status: "disputed", problem: problem(over) });
      const html = await draw(SellerOrderPage);
      return { html, problem: html.indexOf(s.problemTitle), items: html.indexOf(`>${o.items}<`), history: html.indexOf(o.timeline) };
    };
    for (const status of ["open", "seller_responded"]) {
      const waiting = await at({ status });
      expect(waiting.problem, status).toBeGreaterThan(-1);
      expect(waiting.problem, status).toBeLessThan(waiting.items);
      expect(waiting.html, status).toContain("A scratch on the screen");
      // Its four answers (D-176), a word to the buyer, and a photo.
      expect(fields(waiting.html), status).toEqual(["way", "way", "way", "way", "body", "file"]);
      // One way to answer, not a second button for the same.
      expect(waiting.html.split(`>${s.problemReply}<`), status).toHaveLength(2);
    }
    const over = await at({ stage: "done", status: "resolved", decision: "seller_refunded" });
    expect(over.problem).toBeGreaterThan(over.items);
    expect(over.problem).toBeLessThan(over.history);
    expect(fields(over.html)).toEqual([]);
  });

  it("name the problem on the first screens too, above the numbers and above the orders that want an answer", async () => {
    const first = { seller_order_id: "00000000-0000-4000-8000-000000000007", order_code: "MX-WORRY" };
    answers[`${SHOP}/summary`] = { ...(answers[`${SHOP}/summary`] as object), orders: { problems: 1, problem_first: first, new: 0, answer_first: null, to_prepare: 0 } };
    const line = [`/en/seller/${ID}/orders/${first.seller_order_id}`, "A buyer reported a problem: MX-WORRY"];
    const overview = await draw(OverviewPage);
    expect(links(overview)).toContainEqual(line);
    expect(overview.indexOf("MX-WORRY")).toBeLessThan(overview.indexOf(s.newOrders));
    expect(links(await draw(SellerOrdersPage))).toContainEqual(line);
    // Whichever list of orders is open.
    for (const tab of ["confirmed", "ready", "on_the_way", "done", "all"]) expect(links(await draw(SellerOrdersPage, { tab })), tab).toContainEqual(line);
  });

  it("speak to the shop of what waits for it, of what was collected, and of why a delivery failed", async () => {
    const shown = async (over: object) => {
      answers[`${SHOP}/orders`] = [order(over)];
      answers[`${SHOP}/orders/{seller_order_id}`] = order(over);
      return [words(await draw(SellerOrdersPage, { tab: "all" })), words(await draw(SellerOrderPage))] as const;
    };
    for (const html of await shown({})) {
      expect(html).toContain(`|${s.waitsForYou}|`);
      expect(html).not.toContain(en.status.placed);
    }
    const [list] = await shown({});
    expect(list).toMatch(/Order MX-A\| \|· 1 Dec 2026\|/);
    const events = [{ to_status: "delivered", occurred_at: "2026-12-02T09:00:00Z", reason: null }];
    const [collectedList, collected] = await shown({ status: "delivered", delivery_method: "shop_collection", events });
    expect(collectedList).toContain(`|${en.steps.collected}|`);
    // On the badge, on its step and the line under the steps, and in the history.
    expect(collected.split(`|${en.steps.collected}|`)).toHaveLength(5);
    expect(collected).not.toContain(`|${en.status.delivered}|`);
    const [, failed] = await shown({ status: "delivery_failed", shipment: { failure_reason: "Nobody opened the gate" } });
    expect(failed).toContain("|Nobody opened the gate|");
  });

  it("call collected in the list of customers what they fetched from the shop", async () => {
    const recent = (delivery_method: string) => ({ seller_order_id: ID, order_code: "MX-A", status: "delivered", placed_at: "2026-12-01T09:00:00Z", total_santim: 100, delivery_method });
    for (const [method, says] of [["shop_collection", en.steps.collected], ["seller_rider", en.status.delivered]] as const) {
      answers[`${SHOP}/customers`] = [{ name: "Demo Buyer", phone: "+251911000778", area_name: "Bole Atlas", orders: 1, completed_orders: 1, last_order_at: "2026-12-01T09:00:00Z", recent_orders: [recent(method)] }];
      expect(links(await draw(CustomersPage))).toContainEqual([`/en/seller/${ID}/orders/${ID}`, `Order MX-A|${says}|ETB 1`]);
    }
  });

  it("ask for legal details only while the application may be changed; later they are read, all but the shop's phone", async () => {
    const legal = { town: STANDS, place_name: null, legal_name: "Hana Trading PLC", trade_name: "Hana Phones", tin: "0012345678", licence_number: "L-1", shop_address: "Bole, by the church", shop_latitude: 9.01, shop_longitude: 38.76, contact_phone: "+251911000777" };
    answers[`${SHOP}/legal`] = legal;
    for (const review_state of ["draft", "needs_documents"]) {
      me.sellers = [shop({ status: "applied", review_state })];
      const html = await draw(LegalPage);
      expect(fields(html), review_state).toEqual(expect.arrayContaining(["legal_name", "tin", "licence_number", "shop_address", "contact_phone"]));
      expect(html, review_state).not.toContain(en.apiErrors.application_locked);
    }
    for (const review_state of ["pending", "approved"]) {
      me.sellers = [shop({ review_state })];
      const html = await draw(LegalPage);
      expect(fields(html), review_state).toEqual(["contact_phone"]);
      expect(html, review_state).toContain(en.apiErrors.application_locked);
      expect(html, review_state).toContain(s.contactPhoneHint);
      for (const value of ["Hana Trading PLC", "Hana Phones", "0012345678", "L-1", "Bole, by the church", "9.01, 38.76"]) expect(html, value).toMatch(new RegExp(`<dd [^>]*>${value}</dd>`));
    }
  });

  it("lead on from a search for a product that found none: to suggest it, or to list the shop's own", async () => {
    const [suggest, own] = [[`/en/seller/${ID}/offers/propose`, s.suggestProduct], [`/en/seller/${ID}/listings/new`, l.new]];
    expect(links(await draw(NewOfferPage, { q: "nokia" })).slice(1)).toEqual([suggest, own]);
    me.sellers = [shop({ capabilities: ["manage_offers"] })];
    expect(links(await draw(NewOfferPage, { q: "nokia" })).slice(1)).toEqual([own]);
  });

  it("say once on the list of offers which one was just added", async () => {
    tellNextPage("offer-added", "Galaxy A16");
    expect(await draw(OffersPage)).toContain(">Offer added: Galaxy A16</p>");
    tellNextPage(null);
    expect(await draw(OffersPage)).not.toContain("Offer added");
  });

  it(`say of a trading shop how it stands beside its name, and what ${BRAND} checked at the end`, async () => {
    const html = words(await draw(OverviewPage));
    expect(html).toMatch(/^Hana Phones\|Shop: Active · Application: Approved\|/);
    const level = `${s.homeLevel.replace("{level}", "2")} · ${s.homeRole.replace("{role}", en.labels.sellerRole.owner)}`;
    expect(html.indexOf(level)).toBeGreaterThan(html.indexOf(s.checksTitle));
    // Who still applies reads all of it on top.
    answers[SHOP] = { ...(answers[SHOP] as object), status: "applied", review_state: "pending" };
    const applying = words(await draw(OverviewPage));
    expect(applying.indexOf(level)).toBeLessThan(applying.indexOf(s.stockTitle));
    expect(applying.split(level)).toHaveLength(2);
  });

  it("offer on the team page only what would not be refused, and never a phone number to type (D-127)", async () => {
    answers[`${SHOP}/members`] = [];
    const offers = `>${en.invite.make}</button>`;
    const one = await draw(TeamPage);
    // One role that can be given: it is said, not asked.
    expect(one).toContain(fill(en.invite.roleIs, { role: en.labels.sellerRole.manager }));
    expect(one).toContain(fill(en.invite.places, { free: 1, seats: 2 }));
    expect(one).toContain(offers);
    expect(one).not.toMatch(/<select|type="tel"|name="phone"/);
    // Several: only those the API says can be given today.
    answers[`${SHOP}/invitations`] = room({ roles: ["manager", "orders"] });
    const several = await draw(TeamPage);
    expect([...several.matchAll(/<option value="([a-z]+)"/g)].map(([, role]) => role)).toEqual(["manager", "orders"]);
    // No place, no approved shop, no team at all: why, and nothing to press.
    for (const reason of ["seat_limit_reached", "member_needs_approved_shop", "individual_has_no_team", "seller_closed"] as const) {
      answers[`${SHOP}/invitations`] = room({ can_invite: false, reason, places_free: 0 });
      const html = await draw(TeamPage);
      expect(html, reason).toContain(en.apiErrors[reason]);
      expect(html, reason).not.toContain(offers);
    }
  });

  it("show whoever made a link who accepted it, and let nobody else confirm (D-127)", async () => {
    answers[`${SHOP}/members`] = [];
    const link = (over: object) => ({ id: "i", role: "manager", status: "pending", created_at: "2026-12-01T09:00:00Z", expires_at: "2099-12-04T09:00:00Z", invited_by: "Hana", mine: true, accepted_at: null, accepted_by: null, ...over });
    const accepted = { status: "accepted", accepted_at: "2026-12-01T10:00:00Z", accepted_by: { name: "Sara", phone: "+251911000050", phone_last4: "0050", email: "sara@example.com" } };
    const drawn = async (over: object) => {
      answers[`${SHOP}/invitations`] = room({ can_invite: false, reason: "seat_limit_reached", places_free: 0, invitations: [link(over)] });
      return draw(TeamPage);
    };
    const waiting = await drawn({});
    expect(waiting).toContain(en.invite.pending);
    expect(waiting).toContain(`>${en.invite.cancel}</button>`);
    expect(waiting).not.toContain(`>${en.invite.confirm}</button>`);
    const mine = await drawn(accepted);
    expect(mine).toContain(fill(en.invite.accepted, { who: "Sara" }));
    for (const detail of ["+251911000050", "sara@example.com", en.invite.doubt, `>${en.invite.confirm}</button>`, `>${en.invite.notThem}</button>`]) expect(mine).toContain(detail);
    expect(mine).not.toContain(en.invite.unproven);
    // Both answers say of whom, for whoever goes by ear.
    expect(mine.match(/aria-describedby="accepted-i"/g)).toHaveLength(2);
    expect(mine).toContain('id="accepted-i"');
    // Everyone else who manages the team sees that somebody accepted, and not
    // who: the person was told that only whoever invited them sees it.
    for (const seen of [null, accepted.accepted_by]) {
      const others = await drawn({ ...accepted, accepted_by: seen, mine: false, invited_by: "Abel" });
      expect(others).toContain(fill(en.invite.acceptedOther, { maker: "Abel" }));
      for (const detail of ["Sara", "+251911000050", "sara@example.com", `>${en.invite.confirm}</button>`]) expect(others).not.toContain(detail);
      expect(others).toContain(`>${en.invite.cancel}</button>`);
    }
    // Someone whose account has no name is called by their number.
    expect(await drawn({ ...accepted, accepted_by: { ...accepted.accepted_by, name: null } })).toContain(fill(en.invite.accepted, { who: "+251911000050" }));
    // An account made with an email address nobody has confirmed: anyone can
    // have typed that name, and the page says so before the button.
    const nameOnly = await drawn({ ...accepted, accepted_by: { name: "Sara", phone: null, phone_last4: null, email: null } });
    expect(nameOnly.indexOf(en.invite.unproven)).toBeGreaterThan(0);
    expect(nameOnly.indexOf(en.invite.unproven)).toBeLessThan(nameOnly.indexOf(`>${en.invite.confirm}</button>`));
    // Among MarkX's staff only the last digits are shown: they are proof too.
    expect(await drawn({ ...accepted, accepted_by: { name: "Sara", phone: null, phone_last4: "0050", email: null } })).not.toContain(en.invite.unproven);
  });

  it("ask whoever makes a link for a name when their account has none, so that the person sees who invites them (D-127)", async () => {
    answers[`${SHOP}/members`] = [];
    answers[`${SHOP}/invitations`] = room({});
    const before = me.name;
    me.name = null;
    expect(await draw(TeamPage)).toMatch(new RegExp(`${en.invite.yourName}</span><input[^>]* required=""[^>]* name="name"|${en.invite.yourName}</span><input[^>]*name="name"[^>]*required`));
    me.name = "Almaz";
    expect(await draw(TeamPage)).not.toContain(en.invite.yourName);
    me.name = before;
  });

  it(`tell ${BRAND} staff, where they refuse a shop's application, that the shop reads their reason`, () => {
    const form = renderToStaticMarkup(createElement(SellerDecision, { sellerId: ID, t: en as unknown as Messages }));
    const [, hint] = /<input (?=[^>]*name="reason")(?=[^>]*aria-describedby="([^"]*)")[^>]*>/.exec(form) ?? [];
    expect(form).toContain(`<p id="${hint}" class="text-sm text-slate">${en.admin.rejectReasonHint}</p>`);
    // It stands with refusing, not with asking for documents.
    expect(form.indexOf(en.admin.rejectReasonHint)).toBeGreaterThan(form.indexOf(`>${en.admin.rejectApplication}</h3>`));
    expect(form.split(en.admin.rejectReasonHint)).toHaveLength(2);
  });
});

describe("the bills to pay (D-175)", () => {
  const p = en.billPay;
  const said = { id: ID, said_at: "2026-12-01T09:00:00Z", paid_on: "2026-12-01", method: "telebirr", amount_santim: 555_00, reference: "BFG7H2K1LM", answer: null, answered_at: null, answer_words: null };
  const bill = (over: object = {}) => ({ id: ID, seller_id: ID, shop_name: "Hana Phones", month: "2026-11-01", number: "123455", status: "sent", sales_santim: 1_850_000, fees_santim: 555_00, reversals_santim: 0, credit_santim: 0, total_santim: 555_00, came_santim: 0, left_santim: 555_00, received_santim: 0, stands: "0.0.", over_waits_santim: 0, can_claim: true, claim: null, claims: [], payments: [], went_on: [], created_at: "2026-11-02T09:00:00Z", sent_at: "2026-11-02T09:00:00Z", due_at: "2026-11-16T09:00:00Z", lines: [], ...over });
  const nothing = { ...said, answer: "nothing", answered_at: "2026-12-02T09:00:00Z", answer_words: "Not in our telebirr." };
  const came = (at: string) => ({ kind: "paid", at, amount_santim: 555_00, for_bill_santim: 555_00, over_santim: 0, method: "telebirr", reference: "BFG7H2K1LN" });

  it("stand on a page of their own, with the number of each and \"I have paid\"; other pages lead there and carry no form", async () => {
    const owed = { bills: [bill(), bill({ id: ID.replace("1", "2"), number: "223344", claim: said })], credit_santim: 0, payment_details: "telebirr 0911 000 000", pause_after_days: 7 };
    answers["/api/v1/seller/owed"] = owed;
    const html = await draw(OwedPage);
    expect(words(html)).toContain("telebirr 0911 000 000");
    for (const number of ["123455", "223344"]) expect(html).toMatch(new RegExp(`data-bill-number=""(?:(?!</div>).)*${number}`));
    expect(html.match(/data-say-paid=""/g)).toHaveLength(2);
    expect(html).toContain(p.looking);
    // Nothing can pause the orders of a shop that is closed.
    expect(html).not.toContain(p.holds);
    const short = renderToStaticMarkup(OwedBills({ owed: owed as never, lang: "en", t: en as unknown as Messages }));
    expect(short).toContain('href="/en/seller/owed"');
    expect(short).not.toContain("data-say-paid");
    answers["/api/v1/seller/owed"] = { ...owed, bills: [] };
    expect(words(await draw(OwedPage))).toContain(p.owedNone);
  });

  it("say what staff did not find until money came after it, of a paid bill too", async () => {
    const read = async (over: object) => {
      answers[`${SHOP}/bills/{bill_id}`] = { bill: bill(over), payment_details: "telebirr", pause_after_days: 7 };
      return words(await draw(BillPage));
    };
    expect(await read({ claims: [nothing] })).toContain(p.nothingNow);
    const paid = await read({ status: "paid", left_santim: 0, came_santim: 555_00, claims: [nothing], payments: [came("2026-12-01T10:00:00Z")] });
    expect(paid).toContain("Not in our telebirr.");
    expect(paid).toContain(p.nothingPaid);
    expect(paid).not.toContain(p.nothingNow);
    const after = await read({ status: "paid", left_santim: 0, came_santim: 555_00, claims: [nothing], payments: [came("2026-12-03T10:00:00Z")] });
    expect(after).not.toContain(p.nothingTitle);
  });
});

describe("the cart and checkout", () => {
  it(`say to ${BRAND} staff that they cannot shop in this session, before anything is filled in`, async () => {
    me.session_kind = "staff";
    for (const page of [CartPage, CheckoutPage]) {
      asked = [];
      const html = await draw(page);
      expect(/<h1 [^>]*>(.*?)<\/h1>/.exec(html)?.[1]).toBe(o.staffOnly);
      expect(html).toContain(en.auth.signOut);
      expect(asked).toEqual([]);
    }
    me.session_kind = "customer";
    for (const page of [CartPage, CheckoutPage]) expect(await draw(page)).not.toContain(o.staffOnly);
  });
});
