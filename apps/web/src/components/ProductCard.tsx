import type { CardFacts, DeliveredToZone, ProductCard as Card } from "@/lib/api/types";
import { productAddress } from "@/lib/browse";
import { formatCount, formatPrice, formatRating } from "@/lib/format";
import { around, fill, type Locale, type Messages } from "@/lib/i18n";
import { CHECK, SHOP, STAR } from "@/lib/icons";
import { sayWhen } from "@/lib/shop-hours";
import { CARD } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

import { Icon } from "./Icon";
import { PageLink } from "./PageLink";

/** A product's photo at the top of its card: the API's small thumbnail
 * (within 320 px and 30 KB, D-062) in a square. It is fetched when the square
 * comes near the screen: `loading="lazy"` alone fetches four screens ahead,
 * and sideways too; a square the browser does not draw yet
 * (`content-visibility`) asks for nothing. `eager`: the few seen at once. */
function CardPhoto({ url, eager }: { url: string; eager: boolean }) {
  return (
    <span className="block aspect-square border-b border-line bg-white [content-visibility:auto]">
      {/* eslint-disable-next-line @next/next/no-img-element -- the worker already made it small (D-062) */}
      <img src={url} alt="" width={320} height={320} loading={eager ? "eager" : "lazy"} decoding="async" className="h-full w-full object-contain" />
    </span>
  );
}

// The same card everywhere (blueprint D.9, I.5; the founder's form of it,
// D-123): a photo, the name in up to two lines, the price, the rating if
// there is one, and the shop whose price it is, with how many more sell it.
// What stands beside each other lines up: the name always takes two lines,
// and the shop is always the last line. In lite mode (C-12) there is no photo
// at all. `facts` is one offer as it is now: its price, its shop, that shop's
// level, and how old the price is. When the search names the buyer's area
// (C-03), that is the offer which costs least brought to their door, and the
// card says the total and how fast it arrives: `door` is that, `null` when
// nobody delivers it there. On a shop's own page the last line is the
// `version` it offers, in place of its name.
export function ProductCard({ card, facts, lang, t, lite = false, door, zone, eager = false, version }: {
  card: Pick<Card, "slug" | "name" | "thumb_url" | "min_price_santim" | "price_is_fresh">;
  facts?: Omit<CardFacts, "product_id">;
  lang: Locale;
  t: Messages;
  lite?: boolean;
  door?: DeliveredToZone | null;
  zone?: string | null;
  eager?: boolean;
  version?: string;
}) {
  const santim = facts ? facts.price_santim : card.min_price_santim;
  const price = santim === null ? null : formatPrice(santim, lang);
  const [before, after] = facts?.prices_differ ? around(t.card.from, "price") : ["", ""];
  const more = facts?.other_shops ?? 0;
  return (
    <PageLink href={productAddress(lang, card.slug, facts?.variant_id, zone)} className={`relative flex h-full flex-col overflow-hidden ${CARD} hover:border-highland`}>
      {card.thumb_url && !lite ? <CardPhoto url={card.thumb_url} eager={eager} /> : null}
      <span className="flex flex-1 flex-col gap-1 p-2.5">
        <span lang={langOf(card.name, lang)} className="line-clamp-2 min-h-[2lh] text-sm wrap-anywhere">{card.name}</span>
        {price ? (
          <span className="price text-base">
            {before ? <span className="text-xs font-normal">{before}</span> : null}
            <span className="inline-block">{price}</span>
            {after ? <span className="text-xs font-normal">{after}</span> : null}
          </span>
        ) : (
          <span className="text-sm font-semibold text-clay">{t.card.outOfStock}</span>
        )}
        {/* The shop is away, or closed for longer than an order may wait (D-171). */}
        {price && facts?.takes_orders === false ? (
          <span className="text-xs font-semibold text-clay">{facts.orders_from ? fill(t.opening.cardAgain, { when: sayWhen(facts.orders_from, lang, t.opening) }) : t.opening.cardAway}</span>
        ) : price && !(facts ?? card).price_is_fresh ? <span className="text-xs text-slate">{t.card.stale}</span> : null}
        {door ? (
          <span className="text-xs">
            <span className="block font-semibold">{fill(t.card.toDoor, { price: formatPrice(door.total_santim, lang) })}</span>
            <span className="block text-slate">{fill(t.card.arrivesWithin, { hours: facts?.door_hours ?? door.fastest_hours })}</span>
          </span>
        ) : door === null ? (
          <span className="text-xs text-slate">{facts?.is_digital ? t.digital.noDelivery : t.card.noDelivery}</span>
        ) : null}
        {facts?.rating_average || more > 0 ? (
          <span className="flex flex-wrap items-center justify-between gap-x-2 text-xs">
            {facts?.rating_average ? (
              <span className="flex items-center gap-1">
                <Icon d={STAR} solid className="h-4 w-4 text-highland" />
                <span className="sr-only">{fill(t.reviews.stars, { stars: formatRating(facts.rating_average) })}</span>
                <span aria-hidden="true" className="font-semibold">{formatRating(facts.rating_average)}</span>
                <span className="text-slate">({formatCount(facts.rating_count)})</span>
              </span>
            ) : null}
            {more > 0 ? <span className="font-semibold text-slate">{more === 1 ? t.card.moreShop : fill(t.card.moreShops, { count: more })}</span> : null}
          </span>
        ) : null}
        {version !== undefined ? (
          <span className="mt-auto pt-1 text-xs text-slate">{version}</span>
        ) : (
          // The shop's name has the line to itself on a phone: its icon would
          // take a fifth of it.
          <span className="mt-auto flex items-center gap-1 pt-1 text-xs text-slate">
            <Icon d={SHOP} className="h-4 w-4 max-md:hidden" />
            <span className="truncate">{facts?.store_name ?? t.card.noShop}</span>
            {facts && facts.store_level >= 2 ? (
              <>
                <Icon d={CHECK} className="h-4 w-4 text-highland" />
                <span className="sr-only">{fill(t.card.level, { level: facts.store_level })}</span>
              </>
            ) : null}
          </span>
        )}
      </span>
    </PageLink>
  );
}
