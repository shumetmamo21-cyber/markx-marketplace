import { describe, expect, it } from "vitest";

import { ordersHref, ordersView, pageBefore, pageOf } from "./orders-view";
import { safeNext } from "./safe-next";

// D-124: which orders the page shows, and the address that says so.

const ID = "0190f3a2-7c11-7abc-8def-0123456789ab";

describe("the buyer's orders", () => {
  it("shows all, or those to receive, from the newest", () => {
    expect(ordersView({})).toEqual({ show: "all" });
    expect(ordersView({ show: "to_receive" })).toEqual({ show: "to_receive" });
    expect(ordersView({ show: ["to_receive", "all"] })).toEqual({ show: "to_receive" });
  });
  it("goes on where a page ended", () => {
    expect(ordersView({ before: ID })).toEqual({ show: "all", before: ID });
    expect(ordersView({ show: "to_receive", before: ID })).toEqual({ show: "to_receive", before: ID });
  });
  it("opens the newest of all for anything it does not know", () => {
    for (const odd of ["x", "", `${ID}x`, ID.toUpperCase(), "'; drop"]) expect(ordersView({ show: "odd", before: odd }), odd).toEqual({ show: "all" });
  });
  it("shows a page of them, and the way on only where more follow", () => {
    const rows = [..."cba"].map((id) => ({ id }));
    expect(pageOf(rows, 2)).toEqual({ page: [{ id: "c" }, { id: "b" }], older: "b" });
    expect(pageOf(rows, 3)).toEqual({ page: rows, older: null });
    expect(pageOf([], 3)).toEqual({ page: [], older: null });
    expect([pageBefore(ID), pageBefore([ID, "x"]), pageBefore("x"), pageBefore(undefined)]).toEqual([ID, ID, undefined, undefined]);
  });
  it("has one address for each view, which a sign-in comes back to", () => {
    for (const view of [{ show: "all" }, { show: "to_receive" }, { show: "all", before: ID }, { show: "to_receive", before: ID }] as const) {
      const href = ordersHref("am", view);
      expect(ordersView(Object.fromEntries(new URL(href, "https://markx.example").searchParams))).toEqual(view);
      expect(safeNext(href, "/elsewhere")).toBe(href);
    }
    expect(ordersHref("en", { show: "all" })).toBe("/en/orders");
  });
});
