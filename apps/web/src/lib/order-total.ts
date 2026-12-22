import { isLost } from "./order-progress";

/** What an order comes to (D-124). The API keeps what was ordered; a shop's
 * part that was cancelled, declined or brought back is not paid for, so its
 * amount (`lost`) comes off. `nothing`: no part is left to pay for. */
export function orderTotals(order: { grand_total_santim: number; seller_orders: readonly { status: string; total_santim: number }[] }): { lost: number; total: number; nothing: boolean } {
  const lost = order.seller_orders.filter((part) => isLost(part.status)).reduce((sum, part) => sum + part.total_santim, 0);
  return { lost, total: order.grand_total_santim - lost, nothing: order.seller_orders.every((part) => isLost(part.status)) };
}
