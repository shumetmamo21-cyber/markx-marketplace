import type { components } from "@/lib/api/schema";
import { fill, type Locale } from "@/lib/i18n";
import { placeName } from "@/lib/my-place";
import type { GoesWords } from "@/lib/place-words";

import { PageLink } from "../PageLink";

type Said = components["schemas"]["ShopDeliveryOut"];
/** What the shop sends of a product, and how it can be had otherwise. */
export type Goes = { delivers_by_seller_rider: boolean; delivers_by_partner_courier: boolean; offers_shop_collection: boolean; own_town_only: boolean };
export type OfferDeliveryWords = { sending: GoesWords };

const CHECK = "flex min-h-12 items-center gap-3";

/** Where one product goes (D-180). A shop says once where it sends (its page "Delivery"); a product goes
 * the same way from the moment it is put up (D-182), or only in the shop's town, or nowhere. Where MarkX's
 * prices hold, the two ways of old are chosen for each product. */
export function OfferDelivery({ said, start, lang, href, t }: { said: Said; start?: Goes; lang: Locale; /** The page on which the shop says where it sends. */ href: string; t: OfferDeliveryWords }) {
  const w = t.sending;
  const town = placeName({ en: said.town_name_en, am: said.town_name_am }, lang);
  const elsewhere = said.other_towns !== "none";
  if (said.own_town === "none" && !elsewhere) {
    return (
      <div className="space-y-1 text-sm">
        {/* It goes with all the others as soon as the shop sends. */}
        <input type="hidden" name="rider" value="on" />
        <input type="hidden" name="collection" value="on" />
        <p>{fill(w.pickUpOnly, { town })}</p>
        <PageLink href={href} className="inline-flex min-h-12 items-center font-semibold text-highland underline">{w.sayWhere}</PageLink>
      </div>
    );
  }
  // What the shop does not bring in its own town is picked up there, whatever is said here.
  const collection = said.own_town === "none" ? <input type="hidden" name="collection" value="on" /> : <label className={CHECK}><input type="checkbox" name="collection" defaultChecked={start?.offers_shop_collection ?? true} className="h-5 w-5" />{fill(w.collection, { town })}</label>;
  if (said.own_town === "markx") {
    return (
      <>
        {collection}
        <label className={CHECK}><input type="checkbox" name="rider" defaultChecked={start?.delivers_by_seller_rider ?? true} className="h-5 w-5" />{w.riderInTown}</label>
        <label className={CHECK}><input type="checkbox" name="courier" defaultChecked={start?.delivers_by_partner_courier ?? false} className="h-5 w-5" />{w.courierInTown}</label>
        {elsewhere ? <label className={CHECK}><input type="checkbox" name="own_town_only" defaultChecked={start?.own_town_only ?? false} className="h-5 w-5" />{fill(w.keepHere, { town })}</label> : null}
      </>
    );
  }
  const sent = !start || start.delivers_by_seller_rider || start.delivers_by_partner_courier;
  const now = !sent ? "nowhere" : start?.own_town_only ? "here" : "all";
  return (
    <>
      <label className={CHECK}><input type="radio" name="goes" value="all" defaultChecked={now === "all" || (now === "here" && said.own_town === "none")} className="h-5 w-5" />{w.goesAll}</label>
      {elsewhere && said.own_town !== "none" ? <label className={CHECK}><input type="radio" name="goes" value="here" defaultChecked={now === "here"} className="h-5 w-5" />{fill(w.goesHere, { town })}</label> : null}
      <label className={CHECK}><input type="radio" name="goes" value="nowhere" defaultChecked={now === "nowhere"} className="h-5 w-5" />{fill(w.goesNowhere, { town })}</label>
      {collection}
    </>
  );
}
