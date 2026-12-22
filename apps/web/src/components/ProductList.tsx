import type { CardFacts, DeliveredToZone, ProductCard as Card } from "@/lib/api/types";
import type { Locale, Messages } from "@/lib/i18n";
import { PRODUCT_GRID } from "@/lib/ui";

import { ProductCard } from "./ProductCard";

/** Product cards (D-123): side by side, two across on a phone, or, with
 * `row`, one row that a phone swipes and a wide screen shows in full.
 * `facts` are the search's `on_cards`: each card's price, shop and rating.
 * `eager`: how many are on the screen at once, and so have their photo
 * fetched with the page. `phone`: how many a phone shows. `zone` and `doors`:
 * the buyer's area and the totals to the door there. */
export function ProductList({ cards, facts, lang, t, lite, row = false, columns = PRODUCT_GRID, eager = 0, phone, zone, doors }: {
  cards: Card[];
  facts: CardFacts[];
  lang: Locale;
  t: Messages;
  lite: boolean;
  row?: boolean;
  columns?: string;
  eager?: number;
  phone?: number;
  zone?: string | null;
  doors?: DeliveredToZone[];
}) {
  const byProduct = new Map(facts.map((fact) => [fact.product_id, fact]));
  const door = zone ? new Map(doors?.map((total) => [total.product_id, total])) : undefined;
  return (
    <ul className={row ? "rail md:grid md:grid-cols-4 lg:grid-cols-6" : columns}>
      {cards.map((card, index) => (
        <li key={card.product_id} className={row ? "w-38 md:w-auto" : phone !== undefined && index >= phone ? "max-md:hidden" : undefined}>
          <ProductCard card={card} facts={byProduct.get(card.product_id)} lang={lang} t={t} lite={lite} zone={zone} door={door ? (door.get(card.product_id) ?? null) : undefined} eager={index < eager} />
        </li>
      ))}
    </ul>
  );
}
