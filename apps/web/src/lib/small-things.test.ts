import { readFileSync } from "node:fs";
import { join } from "node:path";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { FindSetting } from "../components/admin/FindSetting";
import { ProblemCard } from "../components/ProblemCard";
import type { Messages } from "./i18n";
import { openOrders } from "./open-orders";
import { plain } from "./setting-groups";
import type { Problem } from "./settling";
import { wasMadeFrom } from "./shop-form-words";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {}, push: () => {} }), usePathname: () => "/en" }));

// Small things that people would notice (D-192).

const T = { en: en as unknown as Messages, am: am as unknown as Messages };
const source = (...path: string[]) => readFileSync(join(process.cwd(), "src", ...path), "utf8");

describe("the orders that keep a shop open", () => {
  const ID = "0193a7c2-0000-7000-8000-000000000001";
  const answer = (details: unknown) => ({ error: { code: "open_orders_remain", details } });
  it("are read from the answer, with how many there are in all", () => {
    expect(openOrders(answer({ open_orders: 40, orders: [{ id: ID, code: "MX-7K3F9Q" }] }))).toEqual({ count: 40, orders: [{ id: ID, code: "MX-7K3F9Q" }] });
  });
  it("are nothing where the answer has none, or something that is no order", () => {
    for (const details of [{}, { open_orders: 2 }, { open_orders: 1, orders: [] }, { open_orders: 1, orders: [{ id: "../x", code: "a" }, null] }]) expect(openOrders(answer(details))).toBeNull();
  });
  it("lead to each order, and to the list where there are more", () => {
    const form = source("components", "seller", "ApplicationForms.tsx");
    expect(form).toContain("href={`${orders}/${one.id}`}");
    expect(form).toContain("open.count > open.orders.length ? <PageLink href={orders}");
  });
});

describe("an offer of the shop for a problem", () => {
  const problem = {
    stage: "buyer", problem_type: "damaged", description: "The glass is broken.", wish: "part_back", goods: [], messages: [], decision: null, settled_by: null, staff_why: null, done_by: null,
    offer: { number: 1, way: "part_back", amount_santim: 50_000, reason: null, goods_back: false, offered_at: "2027-01-04T09:00:00+00:00" }, silent_at: "2027-01-07T09:00:00+00:00", decision_due_at: "2027-01-09T09:00:00+00:00",
  } as unknown as Problem;
  it("says until when the buyer answers, and what happens after that", () => {
    for (const lang of ["en", "am"] as const) {
      const html = renderToStaticMarkup(createElement(ProblemCard, { whose: { orderId: "o-1", partId: "p-1" } as never, part: { problem, items: [] }, digital: false, photos: [], photoPath: "/x", lang, t: T[lang] }));
      expect(html).toContain(lang === "en" ? "Answer until 7 Jan 2027, 12:00. When you have said nothing by then, MarkX&#x27;s staff decide too." : "እስከ");
      if (lang === "am") expect(html).toContain("እስከዚያ ምንም ካላሉም የማርክኤክስ ሰራተኞች ይወስናሉ።");
    }
  });
});

describe("the words of packing", () => {
  it("the button says what the shop has done, and the state what it is; the guide names the button", () => {
    expect(am.seller.markReady).toBe("አሽጌያለሁ");
    expect(am.guide.pack1).toContain(`«${am.seller.markReady}»`);
    expect(am.steps.packed).toBe("ታሽጓል");
  });
  it("no message calls something delivered that may have been picked up", () => {
    for (const key of ["order_decided_delivered", "order_decided_not_delivered", "order_decided_delivered_for_seller", "order_decided_not_delivered_for_seller", "order_delivered"] as const) {
      expect(en.notifications[key], key).toContain("handed over");
      expect(en.notifications[key], key).not.toContain("delivered");
      expect(am.notifications[key], key).not.toMatch(/ደረሰ|ደርሷል/);
    }
  });
});

describe("the link of a shop in the form", () => {
  it("counts as MarkX's own also with more letters behind it", () => {
    expect(wasMadeFrom("selam-mobayl-1a2b3c", "selam-mobayl")).toBe(true);
    expect(wasMadeFrom("selam-mobayl", "selam-mobayl-1a2b3c")).toBe(true);
    expect(wasMadeFrom("selam-phones", "selam-mobayl")).toBe(false);
  });
});

describe("the settings of the staff", () => {
  const draw = () =>
    renderToStaticMarkup(createElement(FindSetting, {
      groups: [
        { id: "bills", name: "Bills", settings: [{ key: "billing.due_days", words: plain("billing.due_days bill ሂሳብ"), card: "Days to pay" }] },
        { id: "signIn", name: "Signing in", settings: [{ key: "auth.password_min_length", words: plain("password"), card: "Shortest password" }] },
      ],
      t: { label: "Find a setting", hint: "A word of it", found: "Found: {count}", none: "None" },
    }));
  it("stand in groups that are closed at first, each card with its place for a link", () => {
    const html = draw();
    expect(html.match(/<details/g)).toHaveLength(2);
    expect(html).not.toMatch(/<details[^>]* open/);
    expect(html).toContain('id="billing.due_days"');
    expect(html).toContain('type="search"');
    expect(html).toContain('role="status"');
  });
  it("leads by a link to the setting that changed, as before", () => {
    expect(source("lib", "notifications.ts")).toContain("/admin/settings${typeof p.key === \"string\" ? `#${p.key}` : \"\"}");
    expect(source("components", "admin", "FindSetting.tsx")).toContain("window.location.hash.slice(1)");
  });
});
