import type { components } from "./api/schema";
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
  // Of a town the region too: there may be another one of its name (D-180).
  const region = address.town_has_areas === false ? words(address[`region_name_${lang}`]) : "";
  const where = [words(address[`area_name_${lang}`]), region, words(address.landmark)].filter(Boolean).join(", ");
  return who || where ? { who, where, notes: words(address.driver_notes) } : null;
}

/** The buyer's area as the shop reads it before it accepts: a neighbourhood, or a town with its region
 * (D-180). */
export function areaAndTown(area: components["schemas"]["DeliveryAreaOut"], lang: Locale): string {
  const [name, region] = lang === "am" ? [area.area_name_am, area.region_name_am] : [area.area_name_en, area.region_name_en];
  return [name, area.town_has_areas === false && region !== name ? region : null].filter(Boolean).join(", ");
}
