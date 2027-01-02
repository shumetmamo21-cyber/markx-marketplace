// What both checkouts are made of (D-124), drawn without a browser.
import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import type { Messages } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ useRouter: () => ({}), usePathname: () => "/en/checkout", useSearchParams: () => new URLSearchParams() }));

import { CartFirst, CheckoutItems, Emptied } from "./CheckoutParts";
import { GuestCheckout } from "./GuestCheckout";
import { NewAddress } from "./NewAddress";

const t = en as unknown as Messages;
const HAWASSA = { zone: "hawassa", area: "0190a000-0000-7000-8000-000000000001", en: "Hawassa", am: "ሐዋሳ" };

const item = (variant_label: string, over: object = {}) => ({ offer_id: variant_label, product_name: "Galaxy A16", variant_label, unit: "piece", unit_seen: "piece", most_per_order: null, available: 5, quantity: 2, thumb_url: null, made_to_order_days: null, note: null, price_changed: false, price_seen_santim: 1_000_00, price_santim: 1_000_00, problem: null, ...over });
/** The words of each item at the delivery step. */
const lines = (...items: object[]) =>
  [...renderToStaticMarkup(createElement(CheckoutItems, { items: items as never, lang: "en", t })).matchAll(/<li [^>]*>(.*?)<\/li>/g)].map(([, line]) => line!.replace(/<svg.*?<\/svg>/g, "").replace(/<[^>]*>/g, ""));

describe("the parts of checkout", () => {
  // Which places there are, and that one that is switched off is not among them, is the API's answer
  // (`test_d180_all_of_ethiopia.py`); the list comes only when somebody opens the field.
  it("ask where it goes by its name, and begin with the place that the buyer has said (D-180)", () => {
    const terms = { shop_collection: false, max_order_value_santim: 50_000_00 };
    const drawn = (lang: "en" | "am", mine: typeof HAWASSA | null) => [
      createElement(NewAddress, { lang, t, mine, next: "/" }),
      createElement(GuestCheckout, { lang, t, mine, terms, empty: null } as never),
    ].map((form) => renderToStaticMarkup(form));
    for (const lang of ["en", "am"] as const) {
      for (const html of drawn(lang, null)) {
        expect(html).toMatch(/<input[^>]* type="search"[^>]* required=""/);
        expect(html).not.toContain("data-place-chosen");
      }
      for (const html of drawn(lang, HAWASSA)) {
        expect(html).toContain('data-place-chosen="hawassa"');
        expect(html).toContain(lang === "am" ? "ሐዋሳ" : "Hawassa");
        expect(html).not.toContain('type="search"');
      }
    }
  });

  it("ask for a second phone number, and never need it (C-08)", () => {
    const terms = { shop_collection: false, max_order_value_santim: 50_000_00 };
    for (const form of [createElement(NewAddress, { lang: "en", t, mine: null, next: "/" }), createElement(GuestCheckout, { lang: "en", t, mine: null, terms, empty: null } as never)]) {
      const [second] = renderToStaticMarkup(form).match(/<input[^>]* name="phone2"[^>]*>/)!;
      expect(second).toContain('type="tel"');
      expect(second).not.toContain("required");
    }
  });

  it("take the review away when another delivery is chosen, for a guest as for a buyer", () => {
    // In the demo a guest has one delivery only, so no journey can choose
    // another. Both go through the one hook, whose journey a buyer makes.
    const source = (name: string) => readFileSync(new URL(name, import.meta.url), "utf8");
    const hook = source("../lib/ordering.ts");
    expect(/\n  function change\(\) \{(.*?)\n  \}/s.exec(hook)?.[1]).toContain("setReview(null);");
    expect(/\n    choose: \(.*?\) => \{(.*?)\n    \},/s.exec(hook)?.[1]).toContain("change();");
    for (const name of ["Checkout.tsx", "GuestCheckout.tsx"]) {
      expect(source(name), name).toContain("onChoose={(method) => choose(group.store_slug, method as Method)}");
      expect(source(name), name).toMatch(/ choose[,} ][^=]*\} = useOrdering</);
    }
  });

  it("keep the review when another way to pay is chosen, unless an order was sent and never answered", () => {
    const source = (name: string) => readFileSync(new URL(name, import.meta.url), "utf8");
    expect(/\n    repay: \(\) => (.*),\n/.exec(source("../lib/ordering.ts"))?.[1]).toBe("(lost.current.size ? change() : setProblem(null))");
    for (const name of ["Checkout.tsx", "GuestCheckout.tsx"]) expect(source(name), name).toMatch(/onChoose=\{\(method\) => \{\s+setPayment\(method\);\s+repay\(\);\s+\}\}/);
  });

  it("stop asking a guest to complete the human check once it is done, and take no other words away", () => {
    const source = readFileSync(new URL("GuestCheckout.tsx", import.meta.url), "utf8");
    const asked = /setProblem\(\{ code: "(\w+)", text: g\.botCheck \}\)/.exec(source)?.[1];
    const done = /onToken=\{\(value\) => \{(.*?)\n {10}\}\}/s.exec(source)?.[1];
    expect(asked).toBeTruthy();
    expect(done).toContain("token.current = value;");
    expect(done).toContain(`if (value) setProblem((now) => (now?.code === "${asked}" ? null : now));`);
  });

  it("say that nothing is left to order as what came of a button, and only then", () => {
    const shown = (tried: boolean) => renderToStaticMarkup(createElement(Emptied, { tried } as Parameters<typeof Emptied>[0], "Your cart is empty."));
    expect(shown(true)).toBe('<div tabindex="-1" role="status">Your cart is empty.</div>');
    expect(shown(false)).toBe('<div tabindex="-1">Your cart is empty.</div>');
    // Someone who goes by keyboard can be taken to it, as to what the cart has to answer.
    expect(renderToStaticMarkup(createElement(CartFirst, { cart: { groups: [] } as never, said: false, tried: true, lang: "en", t }))).toMatch(/^<p tabindex="-1" role="alert"/);
  });

  it("name what is bought, in which version, and how many", () => {
    expect(lines(item("Black, 128 GB"), item(""))).toEqual(["Galaxy A16 · Black, 128 GB × 2", "Galaxy A16 × 2"]);
  });

  it("name with it what is asked of the shop, and what the cart has to answer first", () => {
    const made = lines(item("", { made_to_order_days: 10, note: "Blue ribbon" }));
    expect(made[0]).toContain("about 10 days");
    expect(made[0]).toContain(`${en.cart.note}: Blue ribbon`);
    expect(lines(item("", { price_changed: true, price_santim: 1_200_00 }))[0]).toContain("The price changed from ETB 1,000 to ETB 1,200.");
    // The checkout has room for one word of it, and leads back to the cart, which says more (D-212, D-215).
    expect(lines(item("", { problem: "out_of_stock" }))[0]).toContain(en.cart.problem_out_of_stock);
  });
});
