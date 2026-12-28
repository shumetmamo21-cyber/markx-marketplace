import type { CardFacts, ProductCard as Card } from "@/lib/api/types";
import type { Locale, Messages } from "@/lib/i18n";
import { PRODUCT_GRID } from "@/lib/ui";

import { ProductCard } from "./ProductCard";

/** Product cards side by side, two across on a phone (D-123, D-179). `facts` are
 * the search's `on_cards`: each card's price, shop and rating. `eager`: how many
 * are on the screen at once, and so have their photo fetched with the page. `place`:
 * what the buyer's place is called; the facts are those for it. */
export function ProductList({ cards, facts, lang, t, columns = PRODUCT_GRID, eager = 0, place, zone, id }: {
  cards: Card[];
  facts: CardFacts[];
  lang: Locale;
  t: Messages;
  columns?: string;
  eager?: number;
  place?: string | null;
  /** The place that the page's own address names, where the browser remembers none. */
  zone?: string;
  id?: string;
}) {
  const byProduct = new Map(facts.map((fact) => [fact.product_id, fact]));
  return (
    <ul id={id} className={columns}>
      {cards.map((card, index) => (
        <li key={card.product_id}>
          <ProductCard card={card} facts={byProduct.get(card.product_id)} lang={lang} t={t} place={place} zone={zone} eager={index < eager} />
        </li>
      ))}
    </ul>
  );
}
