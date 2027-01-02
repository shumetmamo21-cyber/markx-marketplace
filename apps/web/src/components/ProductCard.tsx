import type { CardFacts, ProductCard as Card } from "@/lib/api/types";
import { productAddress } from "@/lib/browse";
import { formatCount, formatPrice, formatRating } from "@/lib/format";
import { around, fill, type Locale, type Messages } from "@/lib/i18n";
import { howLong } from "@/lib/how-long";
import { BOX, CHECK, STAR } from "@/lib/icons";
import { sayWhen } from "@/lib/shop-hours";
import { priced } from "@/lib/units";
import { langOf } from "@/lib/words-lang";

import { Icon } from "./Icon";
import { PageLink } from "./PageLink";

const SQUARE = "aspect-square overflow-hidden rounded-card border border-line group-hover:border-highland";

/** What bringing it costs, and how long it takes. The amount and the time go to the next line together
 * where there is no room for them beside the word: an amount is never torn apart. */
function WayThere({ fee, time, lang, t }: { fee: number; time: string; lang: Locale; t: Pick<Messages, "card"> }) {
  if (fee === 0) return fill(t.card.deliveryFree, { time });
  const [before, after] = around(t.card.delivery, "price");
  return <>{before}<span className="inline-block">{`${formatPrice(fee, lang)}${fill(after, { time })}`}</span></>;
}

/** A product's photo: the API's small one (within 320 px and 30 KB, D-062) in a
 * square with round corners. It is fetched when the square comes near the screen:
 * `loading="lazy"` alone fetches four screens ahead; a square the browser does not
 * draw yet (`content-visibility`) asks for nothing. `eager`: the few seen at once. */
function CardPhoto({ url, eager }: { url: string; eager: boolean }) {
  return (
    <span className={`block ${SQUARE} bg-white [content-visibility:auto]`}>
      {/* eslint-disable-next-line @next/next/no-img-element -- the worker already made it small (D-062) */}
      <img src={url} alt="" width={320} height={320} loading={eager ? "eager" : "lazy"} decoding="async" className="h-full w-full object-contain" />
    </span>
  );
}

// The same card everywhere (D-179, the founder's form of it): the photo, large,
// and below it, with no frame around them, the name in up to two lines, the
// price ("from", where other sizes of it cost more: D-209), the stars if there are any, the shop with its tick, and what bringing it
// to the buyer's place costs once that is known. What stands beside each other
// lines up: the name always takes two lines. That it is sold out, or that its shop
// is away, is said; how old the price is and how many more shops have it stand on
// the product's own page.
//
// `facts` is one offer as it is now: its price, its shop and that shop's level.
// Once the buyer's place is known (`place`: what it is called; C-03, D-180), that is the
// offer which costs least brought there, and the card says for how much and how soon;
// or that it is picked up in that town; or that nobody sends it there.
// On a shop's own page the shop's line is the `version` it offers.
export function ProductCard({ card, facts, lang, t, place, zone, eager = false, version }: {
  card: Pick<Card, "slug" | "name" | "thumb_url" | "min_price_santim">;
  facts?: Omit<CardFacts, "product_id">;
  lang: Locale;
  t: Messages;
  place?: string | null;
  zone?: string;
  eager?: boolean;
  version?: string;
}) {
  const santim = facts ? facts.price_santim : card.min_price_santim;
  const amount = santim === null ? null : facts?.price_from ? fill(t.card.from, { price: formatPrice(santim, lang) }) : formatPrice(santim, lang);
  const price = amount && facts ? priced(amount, facts.unit, t.units) : amount;
  const fee = facts?.door_fee_santim;
  return (
    <PageLink href={productAddress(lang, card.slug, facts?.variant_id, zone)} className="group relative flex h-full flex-col gap-1 rounded-card">
      {card.thumb_url ? <CardPhoto url={card.thumb_url} eager={eager} /> : (
        // Buyers see no product without a photo (D-113); should one be missing, its place is not.
        <span className={`flex ${SQUARE} items-center justify-center bg-mint`}><Icon d={BOX} className="h-10 w-10 text-highland" /></span>
      )}
      <span lang={langOf(card.name, lang)} className="mt-1 line-clamp-2 min-h-[2lh] text-sm wrap-anywhere group-hover:underline">{card.name}</span>
      {price ? <span className="price text-lg">{price}</span> : <span className="text-sm font-semibold text-clay">{t.card.outOfStock}</span>}
      {/* The shop is away, or closed for longer than an order may wait (D-171). */}
      {price && facts?.takes_orders === false ? (
        <span className="text-xs font-semibold text-clay">{facts.orders_from ? fill(t.opening.cardAgain, { when: sayWhen(facts.orders_from, lang, t.opening) }) : t.opening.cardAway}</span>
      ) : null}
      {facts?.rating_average ? (
        <span className="flex items-center gap-1 text-xs">
          <Icon d={STAR} solid className="h-4 w-4 text-highland" />
          <span className="sr-only">{fill(t.reviews.stars, { stars: formatRating(facts.rating_average) })}</span>
          <span aria-hidden="true" className="font-semibold">{formatRating(facts.rating_average)}</span>
          <span className="text-slate">({formatCount(facts.rating_count)})</span>
        </span>
      ) : null}
      {version !== undefined ? (
        <span className="text-xs text-slate">{version}</span>
      ) : (
        <span className="flex items-center gap-1 text-xs text-slate">
          <span className="truncate">{facts?.store_name ?? t.card.noShop}</span>
          {facts && facts.store_level >= 2 ? (
            <>
              <Icon d={CHECK} className="h-4 w-4 text-highland" />
              <span className="sr-only">{fill(t.card.level, { level: facts.store_level })}</span>
            </>
          ) : null}
        </span>
      )}
      {!place || !facts ? null : typeof fee === "number" ? (
        <span className="text-xs font-semibold"><WayThere fee={fee} time={howLong(facts.door_hours ?? 24, t)} lang={lang} t={t} /></span>
      ) : facts.is_digital ? (
        <span className="text-xs text-slate">{t.digital.noDelivery}</span>
      ) : facts.fetch_there ? (
        <span className="text-xs font-semibold">{t.card.fetch}</span>
      ) : facts.not_sent_there ? (
        <span className="text-xs text-slate">{fill(t.card.noDelivery, { place })}</span>
      ) : null}
    </PageLink>
  );
}
