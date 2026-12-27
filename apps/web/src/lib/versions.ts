// Which version of a product its page shows, such as 128 GB or 256 GB (D-123).
import type { RankedOffer } from "./api/types";

/** The version the address names; without one, the first that can be ordered
 * now, in the product's own order; where none can, the first. The API works
 * out the same for its cards (`opens_with` in `search/selectors.py`): a card's
 * link names a version only where this would find another one. */
export function versionShown<V extends { id: string }>(versions: V[], offers: (Pick<RankedOffer, "variant_id" | "in_stock"> & { takes_orders?: boolean })[], named: string): V | undefined {
  const sold = new Set(offers.filter((offer) => offer.in_stock && offer.takes_orders !== false).map((offer) => offer.variant_id));
  return versions.find(({ id }) => id === named) ?? versions.find(({ id }) => sold.has(id)) ?? versions[0];
}
