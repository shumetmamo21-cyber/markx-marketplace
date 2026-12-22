import type { Locale } from "./i18n";
import { isLost } from "./order-progress";

// Where an order goes (D-124), from the copy of the address the API keeps on
// it: whatever the buyer changes later, the order still says where it went.

const words = (value: unknown): string => (typeof value === "string" ? value.trim() : "");

/** Who receives it and where, as lines to read; null when nothing is
 * carried to a door: a digital order, or one whose every part is collected at
 * its shop or came to nothing. */
export function goesTo(order: { address: Record<string, unknown>; is_digital?: boolean; seller_orders: readonly { delivery_method: string; status: string }[] }, lang: Locale): { who: string; where: string; notes: string } | null {
  if (order.is_digital || order.seller_orders.every((part) => part.delivery_method === "shop_collection" || isLost(part.status))) return null;
  const { address } = order;
  const who = [words(address.recipient_name), words(address.phone), words(address.phone2)].filter(Boolean).join(" · ");
  const where = [words(address[`area_name_${lang}`]), words(address.landmark)].filter(Boolean).join(", ");
  return who || where ? { who, where, notes: words(address.driver_notes) } : null;
}
