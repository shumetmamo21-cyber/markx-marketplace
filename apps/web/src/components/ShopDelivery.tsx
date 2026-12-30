import type { components } from "@/lib/api/schema";
import { howLong } from "@/lib/how-long";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { placeName } from "@/lib/my-place";
import { formatPrice } from "@/lib/price";

type Said = components["schemas"]["ShopDeliveryPublicOut"];
type Price = NonNullable<Said["own"]>;
export type ShopDeliveryWords = Pick<Messages, "sends" | "time">;

/** Where a shop stands, in words: the town, and its region where that is another name. */
export function whereItStands(said: Pick<Said, "town_name_am" | "town_name_en" | "region_name_am" | "region_name_en">, lang: Locale, t: Pick<Messages, "sends">): string {
  const town = placeName({ en: said.town_name_en, am: said.town_name_am }, lang);
  const region = placeName({ en: said.region_name_en, am: said.region_name_am }, lang);
  return town === region ? town : fill(t.sends.inRegion, { town, region });
}

/** What a shop says of its deliveries (D-180), for its buyers, for itself and for staff: into its own
 * town, to other towns, and where another price holds. */
export function ShopDelivery({ said, lang, t }: { said: Said; lang: Locale; t: ShopDeliveryWords }) {
  const w = t.sends;
  const town = placeName({ en: said.town_name_en, am: said.town_name_am }, lang);
  const price = ({ fee_santim, days }: { fee_santim: number; days: number }) =>
    fill(fee_santim === 0 ? w.free : w.price, { price: formatPrice(fee_santim, lang), time: howLong(days * 24, t) });
  const carried = (carrier: Price["carrier"]) => (carrier === "transport" ? w.byTransport : w.byRider);
  if (said.own_town === "none" && said.other_towns === "none") return <p>{fill(w.nowhere, { town })}</p>;
  return (
    <div className="space-y-2">
      <p>
        {said.own ? `${fill(w.inTown, { town })} ${fill(w.withWho, { price: price(said.own), who: carried(said.own.carrier) })}`
          : said.own_town === "markx" ? fill(said.whole_town === false ? w.markxSome : w.markx, { town }) : fill(w.notInTown, { town })}
      </p>
      <p>
        {said.other_towns === "none" ? fill(w.notElsewhere, { town })
          : said.others ? `${w.elsewhere} ${fill(w.withWho, { price: price(said.others), who: carried(said.others.carrier) })}`
          : `${w.someOnly} ${said.carrier ? carried(said.carrier) : ""}`}
      </p>
      {said.prices.length ? (
        <ul className="divide-y divide-line">
          {said.prices.map((one) => (
            <li key={one.region ?? one.town} className="flex flex-wrap justify-between gap-x-4 py-1">
              <span>{placeName({ en: one.name_en, am: one.name_am }, lang)}{one.region ? ` (${w.region})` : ""}</span>
              <span className="font-semibold">{typeof one.fee_santim === "number" && one.days ? price({ fee_santim: one.fee_santim, days: one.days }) : w.notThere}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
