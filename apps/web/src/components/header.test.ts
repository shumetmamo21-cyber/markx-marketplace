// The number on the cart, the header's search box and the phone's bottom bar
// (D-123), without a browser.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { Messages } from "@/lib/i18n";

const at = { path: "/en/cart", query: "" };
vi.mock("next/navigation", () => ({ usePathname: () => at.path, useSearchParams: () => new URLSearchParams(at.query), useRouter: () => ({}) }));

import { BottomNavLink } from "./BottomNavLink";
import { CartBadge } from "./CartBadge";
import { SearchForm } from "./SearchForm";

beforeEach(() => Object.assign(at, { path: "/en/cart", query: "" }));

describe("the number on the cart", () => {
  it("is said in words too, one item and several", () => {
    const said = (items: number) => renderToStaticMarkup(createElement(CartBadge, { counted: { items }, words: { one: "1 item", many: "{count} items" } })).replace(/<[^>]+>/g, "|");
    expect([0, 1, 3, 120].map(said)).toEqual(["", "|1||1 item|", "|3||3 items|", "|99+||120 items|"]);
  });

  it("is told by everything that changes the cart", () => {
    const files = readdirSync("src", { recursive: true, encoding: "utf8" }).filter((file) => file.endsWith(".tsx")).map((file) => [file, readFileSync(join("src", file), "utf8")] as const);
    const changing = files.filter(([, code]) => /\.(POST|PUT|DELETE)\("\/api\/v1\/(cart\/|checkout(\/guest)?"|me\/orders\/\{order_id\}\/reorder)/.test(code));
    expect(changing.length).toBeGreaterThanOrEqual(5);
    for (const [file, code] of changing) expect(code, file).toMatch(/\b(tellCartCount|recountCart)\(/);
  });
});

describe("the search box", () => {
  const box = (lang: "am" | "en") => renderToStaticMarkup(createElement(SearchForm, { lang, t: (lang === "am" ? am : en) as unknown as Messages }));

  it("searches in the page's language", () => {
    expect(box("am")).toContain('action="/am/search"');
    expect(box("en")).toContain('action="/en/search"');
  });

  it("keeps the words that were searched for, and stands empty on every other page", () => {
    Object.assign(at, { path: "/en/search", query: "q=tecno&sort=price" });
    expect(box("en")).toContain('value="tecno"');
    Object.assign(at, { path: "/en/c/phones", query: "q=tecno" });
    expect(box("en")).toContain('value=""');
  });
});

describe("the bottom bar", () => {
  it("marks the page that is shown, and no other", () => {
    const link = (href: string) => renderToStaticMarkup(createElement(BottomNavLink, { href, icon: "M1 1", label: "x" }));
    expect(link("/en/cart")).toContain('aria-current="page"');
    expect(link("/en")).not.toContain("aria-current");
  });
});
