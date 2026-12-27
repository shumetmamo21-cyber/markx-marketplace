// D-141: the facts search engines read on a product's page are the page's own.
import { describe, expect, it } from "vitest";

import { asScript, productFacts } from "./product-facts";

const base = { name: "Galaxy A16", url: "https://markx.example/en/p/a16", pictures: ["https://m.example/1.webp"] };
const offer = (price_santim: number, in_stock = true) => ({ price_santim, in_stock });

describe("a product's facts", () => {
  it("name the prices of the shops that have it, the photos and the rating", () => {
    const facts = productFacts({ ...base, brand: "Samsung", description: "128 GB.", offers: [offer(1_850_000), offer(1_790_050), offer(1, false)], rating: { count: 3, average: 4.5 } as never })!;
    expect(facts).toMatchObject({
      "@type": "Product", name: "Galaxy A16", brand: { name: "Samsung" }, image: base.pictures,
      offers: { priceCurrency: "ETB", lowPrice: "17900.50", highPrice: "18500.00", offerCount: 2, availability: "https://schema.org/InStock" },
      aggregateRating: { ratingValue: 4.5, reviewCount: 3 },
    });
  });
  it("say it when no shop has it now, and leave out what is not known", () => {
    expect(productFacts({ ...base, offers: [offer(500, false)] })).toMatchObject({ offers: { lowPrice: "5.00", offerCount: 1, availability: "https://schema.org/OutOfStock" } });
    const bare = productFacts({ ...base, offers: [], rating: { count: 0, average: null } as never })!;
    for (const key of ["offers", "aggregateRating", "brand", "description"]) expect(bare).not.toHaveProperty(key);
    expect(productFacts({ ...base, pictures: [], offers: [] })).toBeNull();
  });
  it("name no price as in stock that only a shop has that is away (D-171)", () => {
    const facts = (...away: boolean[]) => productFacts({ ...base, offers: away.map((one, at) => ({ price_santim: 100 * (at + 1), in_stock: true, takes_orders: !one })) });
    expect(facts(true, false)).toMatchObject({ offers: { lowPrice: "2.00", offerCount: 1, availability: "https://schema.org/InStock" } });
    expect(facts(true)).toMatchObject({ offers: { availability: "https://schema.org/OutOfStock" } });
  });
  it("cannot end the script they stand in, whatever a shop writes", () => {
    const facts = productFacts({ ...base, name: "</script><script>alert(1)</script>", offers: [] })!;
    expect(asScript(facts)).not.toContain("<");
    expect(JSON.parse(asScript(facts))).toEqual(facts);
  });
});
