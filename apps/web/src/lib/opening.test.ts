import { afterEach, describe, expect, it, vi } from "vitest";

import { askedFor, shapeOf, stepOfItsOwn } from "./opening";

afterEach(() => vi.unstubAllGlobals());

function browserAt(href: string, state: unknown) {
  const pushed: unknown[] = [];
  vi.stubGlobal("window", { location: { href }, history: { state, pushState: (entry: unknown, _: string, address?: string) => pushed.push([entry, address]) } });
  return pushed;
}

describe("between a tap and the page it asks for (D-123)", () => {
  it("knows the shape of every kind of page", () => {
    for (const address of ["/en", "/am", "/en/s/merkato-mobile", "/en?x=1#top"]) expect(shapeOf(address), address).toBe("list");
    for (const address of ["/en/search?q=phone", "/am/search", "/am/c/electronics", "/en/c/phones?sort=price"]) expect(shapeOf(address), address).toBe("results");
    for (const address of ["/en/p/tecno-spark-20", "/am/p/a?variant=1&zone=bole#reviews"]) expect(shapeOf(address), address).toBe("product");
    for (const address of ["/en/cart", "/en/categories", "/en/orders", "/am/account?show=menu", "/en/help", "/en/sign-in?next=%2Fen%2Fp%2Fa", "/en/orders/1", "/en/p/a/share", "/en/s/a/share", "/en/seller/1/orders"]) expect(shapeOf(address), address).toBe("rows");
  });

  it("asks for what was said in a form, and leaves out what was left empty", () => {
    expect(askedFor("/en/search", [["q", " samsung a16 "]])).toBe("/en/search?q=samsung+a16");
    expect(askedFor("/en/search", [["q", "  "]])).toBe("/en/search");
    expect(askedFor("/en/c/phones", [["sort", "price"], ["max", ""], ["condition", ""], ["stock", "1"]])).toBe("/en/c/phones?sort=price&stock=1");
    expect(askedFor("/am/search", [["q", "ስልክ & ራዲዮ"]])).toBe(`/am/search?${new URLSearchParams({ q: "ስልክ & ራዲዮ" })}`);
    expect(askedFor("/en/search", [["photo", new File(["x"], "x.png")]])).toBe("/en/search");
  });

  it("gives a tap its own step in the history, once, and none to the page one is on", () => {
    let pushed = browserAt("https://markx.invalid/en/search?stock=1", { __NA: true });
    stepOfItsOwn("/en/p/tecno-spark-20");
    // The address stays the list's: the next page brings its own.
    expect(pushed).toEqual([[{ markxOpening: true }, undefined]]);
    pushed = browserAt("https://markx.invalid/en/search?stock=1", { __NA: true, markxOpening: true });
    stepOfItsOwn("/en/p/another");
    expect(pushed).toEqual([]);
    pushed = browserAt("https://markx.invalid/en", null);
    stepOfItsOwn("/en");
    expect(pushed).toEqual([]);
    stepOfItsOwn("/am");
    expect(pushed).toHaveLength(1);
  });
});
