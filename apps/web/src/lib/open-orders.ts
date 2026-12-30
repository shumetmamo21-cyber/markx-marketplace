import { detailsOf } from "./api/details";

/** What the API says when a shop cannot be closed: how many orders are still open, and the oldest of
 * them by name (D-192). */
export type OpenOrders = { count: number; orders: { id: string; code: string }[] };

export function openOrders(error: unknown): OpenOrders | null {
  const { open_orders: count, orders } = detailsOf(error) as { open_orders?: number; orders?: OpenOrders["orders"] };
  return count && Array.isArray(orders) && orders.length ? { count, orders } : null;
}
