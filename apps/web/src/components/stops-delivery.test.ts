// One parcel goes one way (D-181): the product that keeps the others in the shop's town is named. And
// whoever sends by bus reads that buyers have to know where to pay.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { Messages } from "@/lib/i18n";

import { WhereToPay } from "./seller/WhereToPay";
import { isStopped, StopsDelivery } from "./StopsDelivery";

type Items = Parameters<typeof StopsDelivery>[0]["items"];
const items = (...stops: [string, boolean][]) => stops.map(([product_name, stops_delivery], at) => ({ offer_id: `${at}`, product_name, stops_delivery })) as unknown as Items;
const words = (html: string) => html.replace(/<[^>]*>/g, "");

describe("a product that is not sent there", () => {
  const cart = items(["Cotton scarf", false], ["Clay cup", true]);
  it("is named, with the place, and with the way to have everything", () => {
    const draw = (collectIn: string | null, lang: "en" | "am" = "en", t: { cart: Messages["cart"] } = en as unknown as Messages) => words(renderToStaticMarkup(createElement(StopsDelivery, { items: cart, place: "Mekelle", collectIn, lang, t: t.cart })));
    expect(isStopped(cart)).toBe(true);
    expect(draw(null)).toBe("Not delivered to Mekelle: Clay cup. Without that, the rest is delivered.");
    expect(draw("Bahir Dar")).toBe("Not delivered to Mekelle: Clay cup. Without that, the rest is delivered. You can also pick up everything at the shop in Bahir Dar.");
    expect(draw(null, "am", am as unknown as Messages)).toContain("Clay cup");
    expect(draw(null, "am", am as unknown as Messages)).not.toContain("scarf");
  });
  it("is nothing where everything goes, or nothing does", () => {
    expect(isStopped(items(["Cotton scarf", false]))).toBe(false);
  });
});

describe("where buyers pay a shop that sends by bus", () => {
  type Said = Parameters<typeof WhereToPay>[0]["said"];
  const said = (over: object) => ({ own_town: "shop", own: { carrier: "seller_rider", fee_santim: 1, days: 1 }, other_towns: "all", carrier: "transport", others: null, prices: [], buyers_can_pay: false, ...over }) as unknown as Said;
  const draw = (over: object) => renderToStaticMarkup(createElement(WhereToPay, { said: said(over), base: "/en/seller/1", t: en as unknown as Messages }));
  it("is asked for until it is written, and only where a bus carries something", () => {
    expect(draw({})).toContain('href="/en/seller/1/buyers-pay"');
    expect(draw({ buyers_can_pay: true })).toBe("");
    expect(draw({ carrier: "seller_rider" })).toBe("");
    expect(draw({ other_towns: "none", carrier: null })).toBe("");
    expect(draw({ carrier: "seller_rider", own: { carrier: "transport", fee_santim: 1, days: 1 } })).toContain("buyers-pay");
  });
});
