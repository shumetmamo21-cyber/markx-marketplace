import { describe, expect, it } from "vitest";

import am from "../../../../../messages/am.json";
import en from "../../../../../messages/en.json";
import { adminBar, adminGroups } from "./menu";

// Blueprint C.4, as apps/api/markx/accounts/permissions.py holds it. The API
// sends a person's capabilities on /me; the menu must show exactly the screens
// those capabilities open, and the API refuses every other call anyway.
const CAPABILITIES: Record<string, string[]> = {
  super_admin: [
    "review_sellers", "view_documents", "curate_catalogue", "moderate_listings", "moderate_reviews",
    "find_orders", "intervene_in_orders", "handle_cases", "approve_money", "change_fees",
    "change_delivery_and_risk", "tune_search", "manage_staff_and_settings", "read_audit_log", "export_data",
  ],
  operations: [
    "review_sellers", "view_documents", "moderate_listings", "moderate_reviews", "find_orders",
    "intervene_in_orders", "handle_cases", "change_delivery_and_risk",
  ],
  support: ["moderate_reviews", "find_orders", "handle_cases"],
  catalogue: ["curate_catalogue", "moderate_listings", "moderate_reviews", "tune_search"],
  finance: ["find_orders", "approve_money", "change_fees", "read_audit_log", "export_data"],
};

// In their groups (D-148), the work first. Each role has exactly the pages it had before.
const ALL = {
  orders: ["problems", "orders", "dispatch", "without-sale"],
  shops: ["sellers", "for-shops", "invitations", "shops-to-call"],
  products: ["products", "catalog", "listings", "channels", "pictures", "asked-for", "reviews", "questions", "reports", "setup"],
  money: ["bills", "fees", "exports"],
  people: ["accounts", "shut-out", "data-requests", "staff"],
  site: ["before-customers", "dashboard", "ops", "search", "places", "delivery", "settings", "audit", "rules", "amharic"],
};
const EXPECTED: Record<string, Record<string, string[]>> = {
  super_admin: ALL,
  operations: {
    orders: ALL.orders, shops: ALL.shops, products: ["listings", "channels", "pictures", "asked-for", "reviews", "questions", "reports"],
    people: ["accounts", "shut-out", "data-requests"], site: ["dashboard", "ops", "places", "delivery", "settings", "rules", "amharic"],
  },
  support: {
    orders: ["problems", "orders", "without-sale"], shops: ["shops-to-call"], products: ["asked-for", "reviews", "questions", "reports"],
    people: ["accounts", "shut-out", "data-requests"], site: ["dashboard", "ops", "rules", "amharic"],
  },
  catalogue: { products: ALL.products, site: ["search", "rules", "amharic"] },
  finance: { orders: ["orders"], money: ALL.money, site: ["dashboard", "ops", "audit", "rules", "amharic"] },
};
/** What the bar at the bottom of a phone opens. */
const BAR: Record<string, string[]> = {
  super_admin: ["", "orders", "sellers", "products", "more"],
  operations: ["", "orders", "sellers", "listings", "more"],
  support: ["", "orders", "shops-to-call", "asked-for", "more"],
  catalogue: ["", "products", "more"],
  finance: ["", "orders", "bills", "more"],
};

describe("the staff menu", () => {
  const page = (href: string) => href.replace(/^\/en\/admin\/?/, "");
  for (const [role, capabilities] of Object.entries(CAPABILITIES)) {
    const groups = adminGroups("en", capabilities, en);
    it(`shows ${role} exactly the pages its capabilities open, in their groups`, () => {
      expect(Object.fromEntries(groups.map((group) => [group.key, group.items.map((item) => page(item.href))]))).toEqual(EXPECTED[role]);
    });
    it(`gives ${role} a bar of at most five places, and every page belongs to exactly one`, () => {
      const bar = adminBar("en", groups, en);
      expect(bar.map((item) => page(item.href))).toEqual(BAR[role]);
      const under = bar.flatMap((item) => item.under);
      // And their own sign-in, which every role changes (D-151), under "More".
      expect(under.map(page).sort()).toEqual([...Object.values(EXPECTED[role]!).flat(), "my-sign-in"].sort());
      expect(bar.at(-1)!.under.map(page)).toContain("my-sign-in");
      // Each place opens a page of its own group.
      for (const item of bar.slice(1, -1)) expect(item.under).toContain(item.href);
    });
  }
  it("has 35 pages, each once", () => {
    expect(new Set(Object.values(ALL).flat()).size).toBe(35);
    expect(Object.values(ALL).flat()).toHaveLength(35);
  });
  it("shows nothing to a role with no capability", () => {
    expect(adminGroups("en", [], en)).toEqual([]);
    expect(adminBar("en", [], en).map((item) => page(item.href))).toEqual(["", "more"]);
  });
  it("labels every item in both languages, and keeps the language in the address", () => {
    const items = (lang: "en" | "am", t: typeof en) => adminGroups(lang, CAPABILITIES.super_admin ?? [], t).flatMap((group) => group.items);
    const [english, amharic] = [items("en", en), items("am", am as typeof en)];
    expect(amharic.map((item) => item.href.replace("/am/", "/en/"))).toEqual(english.map((item) => item.href));
    for (const item of [...english, ...amharic]) {
      expect(item.label.length).toBeGreaterThan(1);
      expect(item.icon).toMatch(/^M/);
    }
    expect(new Set(amharic.map((item) => item.label)).size).toBe(amharic.length);
  });
});
