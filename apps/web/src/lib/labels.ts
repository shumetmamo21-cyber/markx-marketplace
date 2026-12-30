import type { Messages } from "./i18n";

/** A seller order's or order's status in words; unknown ones as they are.
 * `delivery`: how it reaches the buyer. What was collected at the shop was not
 * delivered. */
export function statusLabel(t: Pick<Messages, "status" | "steps">, status: string, delivery?: string): string {
  if (status === "delivered" && delivery === "shop_collection") return t.steps.collected;
  return status in t.status ? t.status[status as keyof Messages["status"]] : status;
}

/** How a shop brings its items, in words. */
export function deliveryLabel(t: Pick<Messages, "checkout">, method: string): string {
  return (t.checkout as Record<string, string>)[`method_${method}`] ?? method;
}

/** The same beside its price: what is picked up is no delivery (D-187). */
export function wayLabel(t: Pick<Messages, "checkout">, method: string): string {
  return `${method === "shop_collection" ? "" : `${t.checkout.delivery} · `}${deliveryLabel(t, method)}`;
}

/** How a part of an order is paid, in words. Cash for goods the buyer
 * collects is paid at the shop, not at a door. */
export function paymentLabel(t: Pick<Messages, "checkout">, method: string, delivery: string): string {
  const words: Record<string, string> = t.checkout;
  return (method === "cash" && delivery === "shop_collection" ? words.pay_cash_shop : words[`pay_${method}`]) ?? method;
}

/** The same for several shops, each with its own way to bring its items. */
export function paymentLabels(t: Pick<Messages, "checkout">, method: string, deliveries: readonly string[]): string {
  return [...new Set(deliveries.map((delivery) => paymentLabel(t, method, delivery)))].join(" · ");
}

type LabelGroup = keyof Messages["labels"];

/** A code the API sends (a staff role, a review state, a document or product
 * status) in the page's language. A code the app does not know yet is shown
 * as it is rather than hidden, so nothing silently disappears. */
export function codeLabel<Group extends LabelGroup>(t: { labels: Pick<Messages["labels"], Group> }, group: Group, code: string): string {
  const labels: Record<string, string> = t.labels[group];
  return labels[code] ?? code;
}

/** Who moved an order, in the staff's history of it (D-164). */
export function actorWords(t: Pick<Messages, "labels"> & { orders: Pick<Messages["orders"], "byRider"> }, actor: string): string {
  if (actor === "rider") return t.orders.byRider;
  return codeLabel(t, actor === "system" ? "actorType" : "author", actor);
}

/** How a closed shop ended, for staff: refused; closed before MarkX had decided, so that its
 * "waiting for review" is over (D-155); or closed after it had been approved. */
export function closedAs(t: { admin: Pick<Messages["admin"], "closedUndecided">; labels: Pick<Messages["labels"], "reviewState" | "sellerStatus"> }, reviewState: string): string {
  if (reviewState === "rejected") return codeLabel(t, "reviewState", reviewState);
  return reviewState === "approved" ? codeLabel(t, "sellerStatus", "closed") : t.admin.closedUndecided;
}
