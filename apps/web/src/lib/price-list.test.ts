import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { Messages } from "./i18n";
import { shareWords, wayBack, wayToOpen } from "./price-list";

const API = readFileSync(fileURLToPath(new URL("../../../api/markx/telegram_bot/texts.py", import.meta.url)), "utf8");
const codes = (start: string) => [...API.matchAll(new RegExp(`^    "${start}_(\\w+)": \\{`, "gm"))].map(([, code]) => code!).filter((code) => code !== "out");
const product = (reason: string) => ({ reason, is_own_listing: true, product_id: "p-1", offers_before: "o-2" });

describe("the way to put right what keeps a product out of the price list (D-188)", () => {
  it("is there for every reason that the shop can do something about", () => {
    const leads = Object.fromEntries(codes("left").map((code) => [code, wayBack(product(code), "en", "s-1", en)?.href ?? null]));
    expect(leads).toEqual({
      sold_out: "/en/seller/s-1/offers?before=o-2",
      paused: "/en/seller/s-1/offers?before=o-2",
      old_price: "/en/seller/s-1/offers?before=o-2",
      no_photo: "/en/seller/s-1/listings/p-1",
      no_photo_markx: "/en/help",
      being_checked: null,
      not_in_catalogue: "/en/seller/s-1/listings/new",
      taken_down: "/en/help",
      other: null,
    });
  });
  it("is one for the whole shop when nobody can order from it", () => {
    const leads = Object.fromEntries(["bill", "away", "closed", "suspended", "level", "not_open", "nothing", "empty", "group"].map((code) => [code, wayToOpen(code, "am", "s-1", am as Messages)]));
    expect(leads.bill).toEqual({ href: "/am/seller/s-1/bills", label: am.seller.navBills, needs: "see_statements" });
    expect(leads.away).toEqual({ href: "/am/seller/s-1/hours", label: am.hours.menu, needs: "edit_store" });
    expect(leads.closed!.href).toBe("/am/seller/s-1/hours");
    expect(leads.suspended!.href).toBe("/am/help");
    for (const code of ["level", "not_open"]) expect(leads[code]!.href).toBe("/am/seller/s-1");
    for (const code of ["nothing", "empty"]) expect(leads[code]!.href).toBe("/am/seller/s-1/offers");
    expect(leads.group!.href).toBe("/am/seller/s-1/price-list");
  });
});

describe("sharing the list", () => {
  it("gives the phone the words alone, so that the link stays at their end", async () => {
    const share = vi.fn(async () => {});
    expect(await shareWords("Alpha\nhttps://markx.example/en/s/alpha", share)).toBe("shared");
    expect(share).toHaveBeenCalledWith({ text: "Alpha\nhttps://markx.example/en/s/alpha" });
  });
  it("says when the person closed it, and when the browser cannot", async () => {
    const refuses = (name: string) => () => Promise.reject(Object.assign(new Error("no"), { name }));
    expect(await shareWords("a", refuses("AbortError"))).toBe("closed");
    expect(await shareWords("a", refuses("NotAllowedError"))).toBe("no");
    expect(await shareWords("a", undefined)).toBe("no");
  });
});
