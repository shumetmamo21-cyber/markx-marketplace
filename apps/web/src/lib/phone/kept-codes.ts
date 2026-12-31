import type { components } from "../api/schema";
import { formatDateTime } from "../format";
import { type Locale, type Messages } from "../i18n";
import { statusLabel } from "../labels";
import type { KeptOrder } from "./names";

type Order = Pick<components["schemas"]["OrderOut"], "code" | "seller_orders">;

/** What a phone keeps of an order for the door (D-203): each code that the page shows now. */
export function keptCodes(order: Order, lang: Locale, t: Messages): Omit<KeptOrder, "at"> {
  return {
    lang,
    code: order.code,
    when: formatDateTime(new Date().toISOString(), lang),
    parts: order.seller_orders.flatMap((part) => (part.handover_code ? [{ shop: part.store_name, status: statusLabel(t, part.status, part.delivery_method), code: part.handover_code }] : [])),
  };
}
