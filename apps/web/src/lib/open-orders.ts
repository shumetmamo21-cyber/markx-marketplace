import { detailsOf } from "./email-sign-in";

/** What the API says when a shop cannot be closed: how many orders are still open, and the oldest of
 * them by name (D-192). */
export type OpenOrders = { count: number; orders: { id: string; code: string }[] };

const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

export function openOrders(error: unknown): OpenOrders | null {
  const { open_orders: count, orders } = detailsOf(error);
  if (typeof count !== "number" || !Array.isArray(orders)) return null;
  const named = (orders as unknown[]).filter((one): one is { id: string; code: string } => {
    const { id, code } = (one ?? {}) as Record<string, unknown>;
    return typeof id === "string" && ID.test(id) && typeof code === "string";
  });
  return named.length ? { count, orders: named } : null;
}
