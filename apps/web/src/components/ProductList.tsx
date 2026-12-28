import type { CardFacts, DeliveredToZone, ProductCard as Card } from "@/lib/api/types";
import type { Locale, Messages } from "@/lib/i18n";
import { PRODUCT_GRID } from "@/lib/ui";

import { ProductCard } from "./ProductCard";

/** Product cards side by side, two across on a phone (D-123, D-179). `facts` are
 * the search's `on_cards`: each card's price, shop and rating. `eager`: how many
 * are on the screen at once, and so have their photo fetched with the page. `zone`
 * and `doors`: the buyer's place and what can be brought there. */
export function ProductList({ cards, facts, lang, t, columns = PRODUCT_GRID, eager = 0, zone, doors, id }: {
  cards: Card[];
  facts: CardFacts[];
  lang: Locale;
  t: Messages;
  columns?: string;
  eager?: number;
  zone?: string | null;
  doors?: DeliveredToZone[];
  id?: string;
}) {
  const byProduct = new Map(facts.map((fact) => [fact.product_id, fact]));
  const door = zone ? new Map(doors?.map((total) => [total.product_id, total])) : undefined;
  return (
    <ul id={id} className={columns}>
      {cards.map((card, index) => (
        <li key={card.product_id}>
          <ProductCard card={card} facts={byProduct.get(card.product_id)} lang={lang} t={t} zone={zone} door={door ? (door.get(card.product_id) ?? null) : undefined} eager={index < eager} />
        </li>
      ))}
    </ul>
  );
}
