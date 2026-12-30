import type { components } from "@/lib/api/schema";
import { formatDate } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { placeName } from "@/lib/my-place";

/** Goods that went by bus, or to another town (D-180, D-187): from where to where (`to`: the buyer's town),
 * with whom and for which day. For staff, who decide about a problem with them. */
export function HowItWent({ part, to, lang, t }: { part: Pick<components["schemas"]["BuyerSellerOrderOut"], "delivery_method" | "shipment" | "town_name_am" | "town_name_en">; to: string; lang: Locale; t: { admin: Pick<Messages["admin"], "wentByBus" | "wentFar">; seller: Pick<Messages["seller"], "farGoes"> } }) {
  const { shipment } = part;
  const bus = part.delivery_method === "transport";
  if (!bus && !shipment.to_other_town) return null;
  const from = placeName({ en: part.town_name_en, am: part.town_name_am }, lang);
  return (
    <p className="text-sm font-semibold wrap-anywhere" data-how-it-went="">
      {fill(bus ? t.admin.wentByBus : t.admin.wentFar, { from, to })}
      {shipment.arrives_on ? ` ${fill(t.seller.farGoes, { name: shipment.courier_name ?? shipment.rider_name ?? "", phone: shipment.courier_phone ?? shipment.rider_phone ?? "", date: formatDate(shipment.arrives_on, lang) })}` : null}
    </p>
  );
}
