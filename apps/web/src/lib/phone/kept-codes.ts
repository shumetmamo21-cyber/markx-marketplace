import type { components } from "../api/schema";
import { formatDateTime } from "../format";
import { type Locale, type Messages } from "../i18n";
import { statusLabel } from "../labels";
import { ARRIVES_WITHIN_DAYS, KEPT_AFTER_ARRIVAL_DAYS, type KeptOrder } from "./names";

type Order = Pick<components["schemas"]["OrderOut"], "code" | "seller_orders" | "is_guest" | "created_at">;
const DAY = 86_400_000;

/** Some days after the last of its goods should be there: as the shop has said it, or else reckoned. */
function until(order: Order): number {
  const should = order.seller_orders.map((part) => Date.parse(part.shipment?.arrives_on ?? part.ready_by ?? "") || Date.parse(order.created_at) + ARRIVES_WITHIN_DAYS * DAY);
  return Math.max(...should) + KEPT_AFTER_ARRIVAL_DAYS * DAY;
}

/** What a phone keeps of an order for the door (D-203): each code that the page shows now. */
export function keptCodes(order: Order, lang: Locale, t: Messages): Omit<KeptOrder, "at"> {
  return {
    lang,
    code: order.code,
    when: formatDateTime(new Date().toISOString(), lang),
    ...(order.is_guest ? { until: until(order) } : {}),
    parts: order.seller_orders.flatMap((part) => (part.handover_code ? [{ shop: part.store_name, status: statusLabel(t, part.status, part.delivery_method), code: part.handover_code }] : [])),
  };
}
