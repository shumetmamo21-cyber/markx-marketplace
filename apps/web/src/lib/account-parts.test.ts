import { describe, expect, it } from "vitest";

import { ACCOUNT_PARTS, accountHref, accountSignIn, accountView, initialOf, showsMenu, showsPart } from "./account-parts";
import { safeNext } from "./safe-next";

// D-124: the account page's parts, each at an address of its own.

describe("what the account page shows", () => {
  it("shows everything at its plain address, as links from before still expect", () => {
    expect(accountView(undefined)).toBe("all");
    expect(showsMenu("all")).toBe(true);
    for (const part of ACCOUNT_PARTS) expect(showsPart("all", part)).toBe(true);
    expect(accountHref("en", "all")).toBe("/en/account");
  });

  it("shows only the header, the orders and the list of parts as the menu", () => {
    expect(accountView("menu")).toBe("menu");
    expect(showsMenu("menu")).toBe(true);
    for (const part of ACCOUNT_PARTS) expect(showsPart("menu", part)).toBe(false);
    // Where the site's own links lead: never to the long page.
    expect(accountHref("am", "menu")).toBe("/am/account?show=menu");
  });

  it("shows one part on its own", () => {
    for (const part of ACCOUNT_PARTS) {
      expect(accountView(part)).toBe(part);
      expect(showsMenu(part)).toBe(false);
      expect(ACCOUNT_PARTS.filter((other) => showsPart(part, other))).toEqual([part]);
    }
  });

  it("opens the menu for a word it does not know", () => {
    for (const odd of ["", "all", "Security", "constructor", "../admin"]) expect(accountView(odd), odd).toBe("menu");
    expect(accountView(["addresses", "security"])).toBe("addresses");
    expect(accountView([])).toBe("all");
  });

  it("keeps the founder's order", () => {
    expect([...ACCOUNT_PARTS]).toEqual(["profile", "addresses", "security", "messages", "language", "help"]);
  });
});

describe("signing in first", () => {
  it("comes back to the same view, through the check of where a sign-in may lead", () => {
    for (const lang of ["en", "am"] as const) {
      for (const view of ["all", "menu", ...ACCOUNT_PARTS] as const) {
        const next = new URL(accountSignIn(lang, view), "https://markx.example").searchParams.get("next");
        expect(next).toBe(accountHref(lang, view));
        expect(safeNext(next, "/elsewhere")).toBe(accountHref(lang, view));
      }
    }
    expect(accountSignIn("en", "all")).toBe("/en/sign-in?next=/en/account");
  });
});

describe("the letter in the round picture", () => {
  it("is the name's first letter, in either alphabet", () => {
    expect(initialOf("selam Tesfaye")).toBe("S");
    expect(initialOf("  ሰላም ተስፋዬ")).toBe("ሰ");
    expect(initialOf("(Abebe)")).toBe("A");
  });
  it("is none for no name or a phone number", () => {
    for (const name of [null, undefined, "", "  ", "+251 911 000 950"]) expect(initialOf(name)).toBe("");
  });
});
