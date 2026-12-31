// Goods really reach the buyer (D-182): a page promises MarkX's price only where there is one, a product goes
// where its shop sends unless the shop says otherwise, and whoever picks goods up reads where and when.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { fill, type Messages } from "@/lib/i18n";

import { PickUpHere } from "./OrderParts";
import { OfferDelivery } from "./seller/OfferDelivery";
import { SendThemToo } from "./seller/SendThemToo";
import { ShopDelivery } from "./ShopDelivery";
import { BRAND, BRAND_AM } from "@/lib/brand";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {} }) }));

const LANGS = [["en", en as Messages], ["am", am as Messages]] as const;
const words = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();
const STANDS = { town_code: "addis_ababa", town_name_en: "Addis Ababa", town_name_am: "አዲስ አበባ", region_name_en: "Addis Ababa", region_name_am: "አዲስ አበባ", place_name: null };
const NOTHING = { ...STANDS, own: null, other_towns: "none", carrier: null, others: null, prices: [] };

describe("what a shop's page says of its deliveries", () => {
  type Said = Parameters<typeof ShopDelivery>[0]["said"];
  const says = (over: object, at = 0) => {
    const [lang, t] = LANGS[at] ?? LANGS[0];
    return words(renderToStaticMarkup(createElement(ShopDelivery, { said: { ...NOTHING, ...over } as unknown as Said, lang, t })));
  };
  it(`promises ${BRAND}'s price for every area, for those that have one, or not at all`, () => {
    expect(says({ own_town: "markx", whole_town: true })).toContain(`at ${BRAND}’s price for your area`);
    expect(says({ own_town: "markx", whole_town: false })).toContain(`at ${BRAND}’s price in the areas that have one. In the others you pick it up at the shop.`);
    for (const at of [0, 1]) expect(says({ own_town: "none", whole_town: true }, at)).not.toMatch(new RegExp(String.raw`${BRAND}|${BRAND_AM}`));
  });
});

describe("where a new product goes", () => {
  type Said = Parameters<typeof OfferDelivery>[0]["said"];
  const form = (over: object) => renderToStaticMarkup(createElement(OfferDelivery, { said: { ...NOTHING, ...over } as unknown as Said, lang: "en", href: "/en/seller/1/delivery", t: en as unknown as Messages }));
  it("is where its shop sends, from the moment it is put up", () => {
    // At MarkX's price: by the shop's own rider, without another word.
    expect(form({ own_town: "markx" })).toMatch(/name="rider"[^>]*checked/);
    expect(form({ own_town: "shop" })).toMatch(/name="goes"[^>]*checked[^>]*value="all"|value="all"[^>]*checked/);
    // While the shop has not said it: it goes with all the others as soon as it does.
    expect(form({ own_town: "none" })).toMatch(/type="hidden" name="rider" value="on"/);
  });
});

describe("the one question about products for pick-up only", () => {
  it("says how many, and gives one press for all, one way to choose and one to leave them", () => {
    for (const [lang, t] of LANGS) {
      const draw = (count: number) => words(renderToStaticMarkup(createElement(SendThemToo, { sellerId: "1", count, lang, t })));
      const twelve = draw(12);
      for (const says of [fill(t.sending.askTitle, { count: 12 }), t.sending.askAll, t.sending.askChoose, t.sending.askNone]) expect(twelve).toContain(says);
      const one = draw(1);
      expect(one).toContain(t.sending.askTitleOne);
      expect(one).toContain(t.sending.askOne);
      expect(one).not.toContain(t.sending.askChoose);
      expect(draw(0)).toBe("");
    }
  });
});

describe("goods that the buyer picks up", () => {
  type Part = Parameters<typeof PickUpHere>[0]["part"];
  const day = { open: "08:30", close: "19:00", break_from: null, break_to: null };
  const here = { address: "Merkato, shop 12", latitude: null, longitude: null, town_name_en: "Jimma", town_name_am: "ጅማ", opening: null, week: [day, day, day, day, day, day, null], working_hours: "" };
  const draw = (over: object, handover_code: string | null = null, status = "confirmed") => words(renderToStaticMarkup(createElement(PickUpHere, { part: { pick_up: { ...here, ...over }, handover_code, status } as unknown as Part, lang: "en", t: en as Messages })));
  it("say where the shop is, when it is open, and to come once they are packed", () => {
    const waits = draw({});
    for (const says of ["Merkato, shop 12 · Jimma", "Monday", "8:30", en.hours.closedDay, en.orders.pickUpWait]) expect(waits).toContain(says);
    expect(draw({}, "123456", "ready")).not.toContain(en.orders.pickUpWait);
    // The link of a buyer with an account never has the code: it says where the code is.
    const elsewhere = draw({}, null, "ready");
    expect(elsewhere).toContain(en.orders.pickUpCodeElsewhere);
    expect(elsewhere).not.toContain(en.orders.pickUpWait);
    expect(draw({ week: null, working_hours: "Every day but Sunday" })).toContain("Every day but Sunday");
    expect(renderToStaticMarkup(createElement(PickUpHere, { part: { pick_up: null } as unknown as Part, lang: "en", t: en as Messages }))).toBe("");
  });
});
