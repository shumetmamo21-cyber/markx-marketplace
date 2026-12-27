import type { components } from "./api/schema";
import { firstWords } from "./link-card";

type Offer = { price_santim: number; in_stock: boolean; takes_orders?: boolean };
type Facts = {
  name: string;
  description?: string;
  brand?: string;
  url: string;
  pictures: string[];
  offers: Offer[];
  rating?: components["schemas"]["RatingSummaryOut"] | null;
};

const birr = (santim: number) => (santim / 100).toFixed(2);

/** What search engines read about a product (schema.org, D-141): only what the page
 * itself says. Null without a photo: buyers see none of those either. */
export function productFacts({ name, description: text, brand, url, pictures, offers, rating }: Facts): Record<string, unknown> | null {
  if (!pictures.length) return null;
  const description = firstWords(text);
  const here = offers.filter((offer) => offer.in_stock && offer.takes_orders !== false);
  const prices = (here.length ? here : offers).map((offer) => offer.price_santim);
  return {
    "@context": "https://schema.org",
    "@type": "Product",
    name,
    ...(description ? { description } : {}),
    ...(brand ? { brand: { "@type": "Brand", name: brand } } : {}),
    url,
    image: pictures,
    // Without a shop that sells it now there is no price to name.
    ...(prices.length ? {
      offers: {
        "@type": "AggregateOffer",
        priceCurrency: "ETB",
        lowPrice: birr(Math.min(...prices)),
        highPrice: birr(Math.max(...prices)),
        offerCount: prices.length,
        availability: `https://schema.org/${here.length ? "InStock" : "OutOfStock"}`,
      },
    } : {}),
    ...(rating?.count && rating.average != null ? { aggregateRating: { "@type": "AggregateRating", ratingValue: rating.average, reviewCount: rating.count, bestRating: 5, worstRating: 1 } } : {}),
  };
}

/** For a `<script type="application/ld+json">`: no word in it can end the script. */
export function asScript(facts: Record<string, unknown>): string {
  return JSON.stringify(facts).replace(/</g, "\\u003c");
}
