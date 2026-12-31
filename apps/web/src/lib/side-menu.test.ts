import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { type CategoryNode, inLanguage, menuCategories, menuItems } from "./side-menu";
import { BRAND } from "@/lib/brand";

// D-118: the side menu behind the header's three lines.

const node = (slug: string, name: string, children: CategoryNode[] = [], is_active = true): CategoryNode => ({ slug, name, is_active, children });

describe("the side menu's categories", () => {
  it("lists every category, children under their parent, each opening its own products", () => {
    const tree = [node("electronics", "Electronics", [node("phones", "Phones"), node("audio", "Audio", [node("headphones", "Headphones")])]), node("books", "Books")];
    const listed = menuCategories("en", tree);
    expect(listed.map((c) => c.name)).toEqual(["Electronics", "Phones", "Audio", "Headphones", "Books"]);
    expect(listed.map((c) => c.depth)).toEqual([0, 1, 1, 2, 0]);
    expect(listed.map((c) => c.href)).toEqual(["/en/c/electronics", "/en/c/phones", "/en/c/audio", "/en/c/headphones", "/en/c/books"]);
    expect(menuCategories("am", tree)[0]?.href).toBe("/am/c/electronics");
  });

  it("leaves out a category that is switched off, with everything under it", () => {
    const tree = [node("electronics", "Electronics", [node("phones", "Phones")], false), node("books", "Books")];
    expect(menuCategories("en", tree).map((c) => c.slug)).toEqual(["books"]);
  });
});

describe("the side menu's items", () => {
  const ids = (signedIn: boolean, hasShop: boolean) => menuItems("en", { signedIn, hasShop }).map((item) => item.id);

  it("offers a visitor everything, with Become a seller and Sign in", () => {
    expect(ids(false, false)).toEqual(["account", "orders", "cart", "becomeSeller", "help", "signIn"]);
  });

  it("offers a signed-in buyer Become a seller and Sign out", () => {
    expect(ids(true, false)).toEqual(["account", "orders", "cart", "becomeSeller", "help", "signOut"]);
  });

  it("offers someone who already sells Your shop in place of Become a seller", () => {
    expect(ids(true, true)).toEqual(["account", "orders", "cart", "yourShop", "help", "signOut"]);
  });

  it("opens the existing pages, Become a seller the seller application", () => {
    const hrefs = Object.fromEntries(menuItems("am", { signedIn: false, hasShop: false }).map((item) => [item.id, item.href]));
    expect(hrefs).toEqual({
      account: "/am/account",
      orders: "/am/orders",
      cart: "/am/cart",
      becomeSeller: "/am/seller",
      help: "/am/help",
      signIn: "/am/sign-in",
    });
    // Signing out is a button, not a page.
    expect(menuItems("en", { signedIn: true, hasShop: false }).find((item) => item.id === "signOut")?.href).toBeNull();
  });

  it("names every item in both languages", () => {
    for (const messages of [en, am]) {
      for (const id of ["account", "orders", "cart", "becomeSeller", "yourShop", "help", "signIn", "signOut"] as const) {
        expect(messages.menu[id].trim(), id).not.toBe("");
      }
      for (const key of ["button", "title", "close", "categories", "categoriesNone", "language", "english", "amharic"] as const) {
        expect(messages.menu[key].trim(), key).not.toBe("");
      }
    }
    expect(am.menu.becomeSeller).toMatch(/[ሀ-፿]/);
    expect(am.menu.categories).toMatch(/[ሀ-፿]/);
  });
});

describe("the side menu's language links", () => {
  it("keep the page and its query, in the other language", () => {
    expect(inLanguage("am", "/en/c/phones", "?sort=price")).toBe("/am/c/phones?sort=price");
    expect(inLanguage("en", "/am")).toBe("/en");
    expect(inLanguage("en", "/am/search", "q=phone")).toBe("/en/search?q=phone");
    expect(inLanguage("en", "/en/cart", "?")).toBe("/en/cart");
    // A path that only starts with the letters of a language is left whole.
    expect(inLanguage("am", "/english-books")).toBe("/am/english-books");
  });
});

describe("the header (D-118)", () => {
  const source = (file: string) => readFileSync(join(fileURLToPath(new URL("../components", import.meta.url)), file), "utf8");

  it(`is a dark green bar with the menu button on the left of ${BRAND}'s own white mark`, () => {
    const header = source("SiteHeader.tsx");
    expect(header).toMatch(/<header className="[^"]*\bbg-pine\b[^"]*\btext-white\b/);
    expect(header.indexOf("<SideMenu")).toBeGreaterThan(-1);
    expect(header.indexOf("<SideMenu")).toBeLessThan(header.indexOf("<Wordmark"));
    expect(header).toMatch(/<Wordmark label=\{t\.brand\.tagline\} white \/>/);
  });

  it("draws the menu button as three lines, named for screen readers, opening a dialog", () => {
    const menu = source("SideMenu.tsx");
    expect(menu).toContain('d="M4 7h16M4 12h16M4 17h16"');
    expect(menu).toContain('aria-haspopup="dialog"');
    expect(menu).toContain("aria-expanded={open}");
    expect(menu).toContain("showModal()");
  });
});
