import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";
import type { ReactNode } from "react";

import { AddToCart } from "@/components/AddToCart";
import { BuyMany } from "@/components/BuyMany";
import { ChooseAndBuy, OfTheChosen } from "@/components/ChooseAndBuy";
import { DeliverTo, deliverToHref } from "@/components/DeliverTo";
import { DigitalBuyerSteps } from "@/components/DigitalSteps";
import { Gallery } from "@/components/Gallery";
import { HidePerson, HideShop } from "@/components/HideThis";
import { Icon } from "@/components/Icon";
import { hiddenShop, ShopHidden } from "@/components/ShopHidden";
import { OpeningLine } from "@/components/OpeningLine";
import type { Count } from "@/components/HowMany";
import { roomHere } from "@/components/NewBuyers";
import { PageLink } from "@/components/PageLink";
import { PriceHistoryChart } from "@/components/PriceHistoryChart";
import { ReportForm } from "@/components/ReportForm";
import { Questions, questionsAsked } from "@/components/Questions";
import { RatingSummary, ReviewItem } from "@/components/Reviews";
import { addToCartLabels } from "@/lib/add-to-cart";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import type { RankedOffer } from "@/lib/api/types";
import { areaCode, one, productAddress } from "@/lib/browse";
import { formatCount, formatPrice, formatRating, timeAgo } from "@/lib/format";
import { myPlace } from "@/lib/here";
import { howLong } from "@/lib/how-long";
import { around, fill, isLocale, type Locale, type Messages } from "@/lib/i18n";
import { CHECK, CLOCK, NEXT, PIN, SHARE, SHIELD, SHOP, STAR, TRUCK } from "@/lib/icons";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { placeName } from "@/lib/my-place";
import { asScript, productFacts } from "@/lib/product-facts";
import { hideTexts, reportTexts } from "@/lib/report";
import { getSignedIn } from "@/lib/session";
import { publicOrigin } from "@/lib/share";
import { asked as askedThere } from "@/lib/there";
import { ifAnswered } from "@/lib/title";
import { BADGE, BUTTON_QUIET, CARD, CHIP, CHIP_CHOSEN, HEADING, LINK } from "@/lib/ui";
import { priced, unitWords } from "@/lib/units";
import { langOf } from "@/lib/words-lang";
import { versionShown } from "@/lib/versions";

const REVIEWS_PER_PAGE = 10;

const load = async (lang: Locale, slug: string) => (await serverApi()).GET("/api/v1/catalog/products/{slug}", { params: { path: { slug }, query: { lang } } });

export async function generateMetadata({ params }: PageProps<"/[lang]/p/[slug]">): Promise<Metadata> {
  const { lang, slug } = await params;
  if (!isLocale(lang)) return {};
  const product = await ifAnswered(async () => found(await load(lang, slug)));
  if (!product) return {};
  const t = await getMessages(lang);
  // A photo, when buyers see one and somebody sells it (D-141, D-144): the API says so.
  const pictures = await ifAnswered(async () => (await (await serverApi()).GET("/api/v1/catalog/products/{slug}/images", { params: { path: { slug: product.slug } } })).data);
  const first = pictures?.on_a_card ? pictures.catalogue.find((picture) => picture.main_url) : undefined;
  return publicPage({
    lang, t, path: `/p/${product.slug}`, title: product.name, description: product.description || undefined,
    // Another photo is another address: a chat keeps the card of the one it knows. The
    // end of its id: the beginning is only the time, the same for photos sent together.
    picture: first ? `/api/v1/cards/products/${product.slug}.jpg?v=${first.id.slice(-12)}` : undefined,
  });
}

/** One price, or the lowest of several with "from". */
const from = (prices: number[], lang: Locale, t: Messages) => {
  const lowest = formatPrice(Math.min(...prices), lang);
  return prices.some((one) => one !== prices[0]) ? fill(t.card.from, { price: lowest }) : lowest;
};

type OfferProps = { offer: RankedOffer; lang: Locale; t: Messages };

/** Who sells it, how far MarkX has checked them, and their stars if they have any. */
function OfferShop({ offer, lang, t }: OfferProps) {
  return (
    <p className="flex min-w-0 flex-wrap items-center gap-x-2 text-sm">
      <PageLink href={`/${lang}/s/${offer.store_slug}`} className="inline-flex min-h-12 items-center gap-2 font-bold wrap-anywhere hover:underline">
        <Icon d={SHOP} className="h-5 w-5 text-highland" />
        {offer.store_name}
      </PageLink>
      <span className={offer.seller_verification_level >= 2 ? "inline-flex items-center gap-1 font-semibold text-highland" : "text-slate"}>
        {offer.seller_verification_level >= 2 ? <Icon d={CHECK} className="h-4 w-4" /> : null}
        {fill(t.card.level, { level: offer.seller_verification_level })}
      </span>
      {offer.store_rating_average ? (
        <span className="inline-flex items-center gap-1">
          <Icon d={STAR} solid className="h-4 w-4 text-highland" />
          <span className="sr-only">{fill(t.reviews.shopStars, { stars: formatRating(offer.store_rating_average) })}</span>
          <span aria-hidden="true" className="font-semibold">{formatRating(offer.store_rating_average)}</span>
          <span className="text-slate">({formatCount(offer.store_rating_count)})</span>
        </span>
      ) : null}
    </p>
  );
}

/** When the shop answers, before anybody orders (D-171). */
function OfferOpening({ offer, lang, t }: OfferProps) {
  return <OpeningLine opening={offer.opening} lang={lang} t={t.opening} className="pb-1" />;
}

/** On what terms: the same facts for every offer. */
function OfferTerms({ offer, lang, t }: OfferProps) {
  // A digital item (D-115): nothing is delivered, so no warranty line.
  const digital = offer.digital_delivery ?? null;
  const condition = offer.condition in t.condition ? t.condition[offer.condition as keyof Messages["condition"]] : offer.condition;
  return (
    <div className="space-y-1 text-sm">
      <p className="text-slate">
        {[condition, digital ? null : offer.warranty_months > 0 ? `${t.product.warranty}: ${fill(t.product.warrantyMonths, { months: offer.warranty_months })}` : t.product.noWarranty].filter(Boolean).join(" · ")}
      </p>
      {digital ? (
        <p>
          <span className={BADGE}>{t.digital[`badge_${digital}`]}</span>{" "}
          <span className="text-slate">{t.digital.productNote}</span>
        </p>
      ) : null}
      {offer.made_to_order_days != null ? <p className="font-semibold text-pine">{fill(t.product.madeToOrder, { days: offer.made_to_order_days })}</p> : null}
      <p className="flex items-center gap-1 text-slate"><Icon d={CLOCK} className="h-4 w-4" />{fill(t.product.confirmed, { ago: timeAgo(offer.price_confirmed_at, lang) })}{offer.price_is_fresh ? null : ` · ${t.card.stale}`}</p>
    </div>
  );
}

const townOf = (offer: RankedOffer, lang: Locale) => (lang === "am" ? offer.town_name_am : offer.town_name_en);

/** What it costs to get it to the buyer's place, as the API worked it out; or that nobody brings it
 * there, and in which town the shop stands (D-180). */
const totalThere = (offer: RankedOffer, price: string, t: Messages) => fill(offer.delivery_method === "transport" ? t.product.totalWithDelivery : t.product.totalToDoor, { price });

/** `total`: of a product in several sizes, what the chosen one costs there. */
function DeliveryFacts({ offer, area, total, lang, t }: OfferProps & { area: string; total?: ReactNode }) {
  const p = t.product;
  const fee = offer.delivery_fee_santim;
  if (fee === null || fee === undefined) {
    const town = townOf(offer, lang);
    return <p>{!offer.brought_in_own_town && !offer.sent_to_other_towns ? fill(p.pickUpOnly, { town }) : offer.in_the_same_town ? fill(p.notDeliveredHere, { town }) : fill(p.notDelivered, { area, town })}</p>;
  }
  return (
    <>
      <p>{fill(fee === 0 ? p.deliveredFree : p.deliveredTo, { area, fee: formatPrice(fee, lang), time: howLong(offer.delivery_promised_hours ?? 24, t) })}</p>
      <p className="font-bold">{total ?? totalThere(offer, formatPrice(offer.total_santim, lang), t)}</p>
      {offer.delivery_method === "transport" ? <p className="text-slate">{p.byTransport}</p> : null}
    </>
  );
}

function Buy({ offer, lang, t, bar = false, count }: OfferProps & { bar?: boolean; count?: Count }) {
  if (!offer.in_stock) return <p className="font-semibold text-clay">{t.product.outOfStock}</p>;
  // The line above it says why, and from when (D-171).
  if (offer.takes_orders === false) return <p className="font-semibold text-clay">{t.opening.notNow}</p>;
  const buy = {
    offerId: offer.id,
    cartHref: `/${lang}/cart`,
    labels: addToCartLabels(t),
    note: offer.made_to_order_days != null ? { label: t.product.note, hint: t.product.noteHint } : undefined,
    price: bar ? priced(formatPrice(offer.price_santim, lang), offer.unit, t.units) : undefined,
  };
  return (
    // Each offer has a button of its own: what was said of one ("Added to your
    // cart") is not said of the next one looked at.
    count && !offer.digital_delivery ? <BuyMany key={offer.id} {...buy} count={count} santim={offer.price_santim} /> : <AddToCart key={offer.id} {...buy} />
  );
}

/** Delivery or collection (D-123): the buyer's place, what delivery there
 * costs and how long it takes, and whether the shop can be collected from. */
function Delivery({ best, area, back, total, lang, t }: { best: RankedOffer; area: string | null; back: string; total?: ReactNode; lang: Locale; t: Messages }) {
  const p = t.product;
  const town = townOf(best, lang);
  const pickUpOnly = !best.brought_in_own_town && !best.sent_to_other_towns;
  return (
    <section aria-labelledby="delivery" className={`space-y-3 p-4 text-sm ${CARD}`}>
      <h2 id="delivery" className="text-base font-bold">{p.deliveryTitle}</h2>
      <div className="flex items-start gap-2">
        <Icon d={TRUCK} className="h-5 w-5 text-highland" />
        <div className="space-y-1">
          {pickUpOnly ? <p>{fill(p.pickUpOnly, { town })}</p>
            : area ? <DeliveryFacts offer={best} area={area} total={total} lang={lang} t={t} />
            : <p>{best.sent_to_other_towns ? p.deliveryAsk : fill(p.ownTownOnly, { town })}</p>}
          {pickUpOnly ? null : <PageLink href={deliverToHref(lang, `${back}#delivery`)} className={area ? LINK : `${BUTTON_QUIET} my-1`}>{area ? t.town.change : t.town.ask}</PageLink>}
        </div>
      </div>
      {pickUpOnly ? null : (
        <p className="flex items-start gap-2">
          <Icon d={PIN} className="h-5 w-5 text-highland" />
          {best.offers_shop_collection ? fill(p.collect, { town }) : p.deliveryOnly}
        </p>
      )}
      <p className="flex items-start gap-2">
        <Icon d={SHIELD} className="h-5 w-5 text-highland" />
        {p.inspect}
      </p>
    </section>
  );
}

// One product (blueprint I.5; the founder's form of it, D-123): its photos,
// the price and the shop of the best offer with its "Add to cart", delivery
// or collection, every shop's offer, then the words, figures and reviews.
export default async function ProductPage({ params, searchParams }: PageProps<"/[lang]/p/[slug]">) {
  const { lang, slug } = await params;
  if (!isLocale(lang)) notFound();
  const raw = await searchParams;
  const t = await getMessages(lang);
  const answer = await load(lang, slug);
  const gone = hiddenShop(answer.error);
  if (gone) return <ShopHidden shop={gone} lang={lang} t={await getMessages(lang)} />;
  const product = found(answer);
  if (product.slug !== slug) redirect(`/${lang}/p/${product.slug}`); // a merged product's old link

  const variants = product.variants.filter((variant) => variant.is_active);
  // Where the browser remembers a place, that is the place (D-180), whatever an old link names.
  const mine = await myPlace();
  const wantedZone = mine?.zone ?? areaCode(one(raw.zone));
  const before = one(raw.reviews);
  const api = await serverApi();
  // Every shop's offers of every version, and from them the version to show.
  const askOffers = (area?: string) => api.GET("/api/v1/catalog/products/{slug}/offers", { params: { path: { slug: product.slug }, query: { zone: area } } });
  const offered = async () => {
    // A place that is no longer served is as if none were chosen.
    const offers = found(await askedThere(wantedZone || undefined, askOffers));
    const variant = versionShown(variants, offers.offers, one(raw.variant));
    // The price-history chart of this version (C-21): a failure leaves it out.
    const history = await api.GET("/api/v1/catalog/products/{slug}/price-history", { params: { path: { slug: product.slug }, query: { variant_id: variant?.id } } });
    return { offers, variant, history };
  };
  // What was asked about it, and what whoever reads this asked (D-172).
  const questions = async () => {
    const signedIn = await getSignedIn();
    const [standing, mine] = await Promise.all([
      api.GET("/api/v1/catalog/products/{slug}/questions", { params: { path: { slug: product.slug }, query: { limit: questionsAsked(one(raw.questions)) } } }),
      signedIn ? api.GET("/api/v1/me/questions", { params: { query: { product: product.slug } } }) : null,
    ]);
    return { signedIn: signedIn !== null, standing: standing.data ?? [], mine: mine?.data ?? [] };
  };
  const [{ offers, variant, history }, reviews, pictures, asked] = await Promise.all([
    offered(),
    api.GET("/api/v1/catalog/products/{slug}/reviews", {
      params: { path: { slug: product.slug }, query: { lang, limit: REVIEWS_PER_PAGE, before: /^[0-9a-f-]{36}$/.test(before) ? before : undefined } },
    }),
    api.GET("/api/v1/catalog/products/{slug}/images", { params: { path: { slug: product.slug } } }),
    questions(),
  ]);
  // In the page's own addresses only where nothing is remembered.
  const zone = mine ? "" : (offers.zone_code ?? "");
  const catalogue = (pictures.data?.catalogue ?? []).flatMap((p, index) => p.main_url && p.thumb_url
    ? [{ id: p.id, main: p.main_url, thumb: p.thumb_url, width: p.width, height: p.height, alt: fill(t.pictures.catalogueAlt, { name: product.name, number: index + 1 }) }]
    : []);
  const first = catalogue[0];
  const realPhotos = (pictures.data?.real_photos ?? []).filter((p) => p.main_url && p.thumb_url);
  // A shop's own product in several sizes or colours (D-209): one offer to read, and a choice to make.
  const ways = product.differs_in ?? [];
  const sized = ways.length ? variants.flatMap((v) => {
    const offer = offers.offers.find((each) => each.variant_id === v.id);
    return offer ? [{ v, offer }] : [];
  }) : [];
  const ranked = ways.length ? sized.filter(({ offer }) => offer.in_stock).concat(sized).slice(0, 1).map(({ offer }) => offer) : offers.offers.filter((offer) => offer.variant_id === variant?.id);
  const best = ranked.find((offer) => offer.is_default) ?? ranked[0];
  // What whoever reads this may order of it (D-215); of the other shops' offers it is asked when it matters.
  const room = best && best.in_stock && best.takes_orders !== false && !best.digital_delivery ? await roomHere(lang, best.id) : null;
  const units = unitWords(t, offers.offers);
  const count = (offer: RankedOffer): Count => ({ lang, unit: offer.unit, units, most: offer.most_per_order, room: offer === best || !room ? room : { ...room, words: [], confirm: null }, t: { quantity: t.cart.quantity, fewer: t.cart.fewer, more: t.cart.more, most: t.product.mostPerOrder } });
  // A digital listing (D-115) has no delivery to compare and no handover to
  // check at: how buying it works is shown instead.
  const allDigital = ranked.length > 0 && ranked.every((offer) => offer.digital_delivery);
  // How many shops sell it; one of them may offer it twice, new and used.
  const sellers = new Set(ranked.map((offer) => offer.store_slug)).size;
  const sold = sellers > 1 ? fill(t.product.soldByShops, { count: sellers }) : fill(t.product.offersCount, { count: ranked.length });
  const area = !offers.zone_code ? null : mine ? placeName(mine, lang) : placeName({ en: offers.zone_name_en ?? "", am: offers.zone_name_am ?? "" }, lang);
  // Every shop behind a review or a photo by its name, also one that does not
  // sell this version today; a link only while it has a page to open.
  const shops = new Map([...(pictures.data?.stores ?? []), ...(reviews.data?.stores ?? [])].map((shop) => [shop.slug, shop]));
  const shopName = (slug: string) => shops.get(slug)?.name ?? slug;
  const rating = reviews.data?.summary;
  const shown = reviews.data?.reviews ?? [];
  const origin = publicOrigin(process.env);
  const path = `/${lang}/p/${product.slug}`;
  // A size that nobody has chosen is not in the page's own addresses either: it would stand chosen there (D-209).
  const named = ways.length && !variants.some((one_) => one_.id === one(raw.variant)) ? undefined : variant?.id;
  const keep = `${named ? `variant=${named}&` : ""}${zone ? `zone=${zone}&` : ""}`;
  const report = reportTexts(t);
  const back = productAddress(lang, product.slug, named);

  // What search engines read of it (D-141): the page's own facts, so the offers it shows.
  const facts = origin ? productFacts({
    name: product.name, description: product.description || undefined, brand: product.brand?.name, url: `${origin}${path}`,
    pictures: catalogue.map((picture) => new URL(picture.main, origin).href), offers: ranked, rating,
  }) : null;
  const open = sized.filter(({ offer }) => offer.in_stock);
  const prices = (open.length ? open : sized).map(({ offer }) => offer.price_santim);
  const totals = (open.length ? open : sized).map(({ offer }) => offer.total_santim);
  const photoOf = (colour: string | null | undefined) => (colour ? (pictures.data?.catalogue ?? []).find((p) => p.colour === colour && p.main_url)?.id : undefined);

  return (
    <div className="space-y-8">
      {facts ? <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: asScript(facts) }} /> : null}
      <DeliverTo place={mine} back={back} lang={lang} t={t} />
      {/* One column on a phone, in this order. On a wide screen the words and
          figures stand under the photos, and the buying beside them both. */}
      <div className="grid gap-x-8 gap-y-6 lg:grid-cols-2 lg:grid-rows-[auto_1fr]">
        <div className="min-w-0 space-y-2">
          <nav aria-label={t.search.category} className="-my-2 flex flex-wrap items-center gap-x-1 text-sm text-slate">
            <PageLink href={`/${lang}/c/${product.category.slug}`} className="inline-flex min-h-12 min-w-12 items-center hover:underline">{product.category.name}</PageLink>
            {product.brand ? <><Icon d={NEXT} className="h-3 w-3" /><span>{product.brand.name}</span></> : null}
          </nav>
          {first ? (
            <Gallery pictures={catalogue} t={{ title: t.pictures.title, of: t.pictures.of, before: t.pictures.before, after: t.pictures.after, picture: t.pictures.number }} />
          ) : null}
        </div>

        <div className="min-w-0 space-y-4 lg:row-span-2 lg:pt-8">
          <div className="space-y-1">
            <h1 lang={langOf(product.name, lang)} className="text-xl font-bold wrap-anywhere md:text-2xl">{product.name}</h1>
            <p className="flex flex-wrap items-center gap-x-4 text-sm">
              {rating?.count && rating.average != null ? (
                <a href="#reviews" className={LINK}>
                  <Icon d={STAR} solid className="h-4 w-4" />
                  <span className="sr-only">{fill(t.reviews.stars, { stars: formatRating(rating.average) })}</span>
                  <span aria-hidden="true">{formatRating(rating.average)}</span>
                  <span className="font-normal text-slate">{rating.count === 1 ? t.reviews.countOne : fill(t.reviews.count, { count: formatCount(rating.count) })}</span>
                </a>
              ) : null}
              {ranked.length > 1 ? <a href="#offers" className={LINK}>{sold}</a> : null}
            </p>
            {product.sold_by ? (
              // A shop's own listing (D-114): one shop, in its own words and photos.
              <p className="flex flex-wrap items-center gap-x-2 text-sm">
                <span className="font-semibold wrap-anywhere">
                  {around(t.product.soldBy, "store")[0]}
                  <PageLink href={`/${lang}/s/${product.sold_by.store_slug}`} className="inline-flex min-h-12 min-w-12 items-center underline">{product.sold_by.store_name}</PageLink>
                  {around(t.product.soldBy, "store")[1]}
                </span>
                {product.handmade ? <span className={BADGE}>{t.product.handmade}</span> : null}
              </p>
            ) : null}
          </div>

          {best && ways.length ? (
            <ChooseAndBuy
              ways={ways}
              picks={sized.map(({ v, offer }) => ({ offerId: offer.id, variantId: v.id, words: v.words ?? [], price: priced(formatPrice(offer.price_santim, lang), offer.unit, t.units), santim: offer.price_santim, there: offer.in_stock, photo: photoOf(v.colour) }))}
              named={one(raw.variant) || null}
              priceOfAll={priced(from(prices, lang, t), best.unit, t.units)}
              count={count(best)}
              orders={best.takes_orders !== false}
              cartHref={`/${lang}/cart`}
              labels={addToCartLabels(t)}
              note={best.made_to_order_days != null ? { label: t.product.note, hint: t.product.noteHint } : undefined}
              t={{ choose: t.sizes.choose, chooseFirst: t.sizes.chooseFirst, soldOut: t.sizes.soldOut, notTogether: t.sizes.notTogether }}
              after={open.length && best.takes_orders !== false ? <Delivery best={best} area={area} back={back} total={<OfTheChosen each={Object.fromEntries(sized.map(({ offer }) => [offer.id, totalThere(best, formatPrice(offer.total_santim, lang), t)]))} all={totalThere(best, from(totals, lang, t), t)} />} lang={lang} t={t} /> : null}
            >
              <div>
                <OfferShop offer={best} lang={lang} t={t} />
                <OfferOpening offer={best} lang={lang} t={t} />
                <OfferTerms offer={best} lang={lang} t={t} />
              </div>
              {best.takes_orders === false ? <p className="font-semibold text-clay">{t.opening.notNow}</p> : open.length ? null : <p className="font-semibold text-clay">{t.product.outOfStock}</p>}
            </ChooseAndBuy>
          ) : best ? (
            <div className="space-y-1">
              <p className="price text-3xl">{priced(formatPrice(best.price_santim, lang), best.unit, t.units)}</p>
              {ranked.length > 1 && best.is_default ? (
                <p className={BADGE}>
                  {t.product.best}
                  {best.default_reason ? ` · ${best.default_reason === "lowest_total_delivered" ? t.product.bestReasonTotal : t.product.bestReasonPrice}` : ""}
                </p>
              ) : null}
            </div>
          ) : (
            <p className="rounded-card bg-mint p-4 font-semibold" data-not-here={offers.only_on_the_site ? "" : undefined}>{offers.only_on_the_site ? t.digital.notHere : t.product.noOffers}</p>
          )}

          {variants.length > 1 && !ways.length ? (
            <section aria-labelledby="variant" className="space-y-2">
              <h2 id="variant" className="text-sm font-bold">{t.product.variant}</h2>
              <ul className="flex flex-wrap gap-2">
                {variants.map((v) => (
                  <li key={v.id}>
                    <PageLink
                      href={productAddress(lang, product.slug, v.id, zone)}
                      scroll={false}
                      aria-current={v.id === variant?.id ? "true" : undefined}
                      className={v.id === variant?.id ? CHIP_CHOSEN : CHIP}
                    >
                      {v.label}
                    </PageLink>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {best && !ways.length ? (
            <>
              <div>
                <OfferShop offer={best} lang={lang} t={t} />
                <OfferOpening offer={best} lang={lang} t={t} />
                <OfferTerms offer={best} lang={lang} t={t} />
              </div>
              <Buy offer={best} lang={lang} t={t} bar count={count(best)} />
              {allDigital ? <><DigitalBuyerSteps t={t.digital} /><p className="text-sm text-slate" data-only-here="">{t.digital.onlyHere}</p></>
                : best.in_stock && best.takes_orders !== false ? <Delivery best={best} area={area} back={back} lang={lang} t={t} />
                : null}
            </>
          ) : null}
        </div>

        {ranked.length > 1 ? (
          <section aria-labelledby="offers" className="min-w-0 space-y-3 lg:col-span-2 lg:row-start-3">
            <h2 id="offers" className={HEADING}>{sold}</h2>
            <ul className="grid gap-3 lg:grid-cols-2">
              {ranked.map((offer) => (
                <li key={offer.id} className={`space-y-3 rounded-card border bg-white p-4 shadow-card ${offer === best ? "border-highland" : "border-line"}`}>
                  <div className="flex flex-wrap items-start gap-x-3">
                    <div className="min-w-0 flex-1 basis-28"><OfferShop offer={offer} lang={lang} t={t} /></div>
                    <div className="ml-auto text-right">
                      <p className="price flex min-h-12 items-center justify-end text-xl">{priced(formatPrice(offer.price_santim, lang), offer.unit, t.units)}</p>
                      {offer === best ? <p className={BADGE}>{t.product.best}</p> : null}
                    </div>
                  </div>
                  <OfferOpening offer={offer} lang={lang} t={t} />
                  <OfferTerms offer={offer} lang={lang} t={t} />
                  {area && offer.in_stock && !offer.digital_delivery ? <div className="text-sm"><DeliveryFacts offer={offer} area={area} lang={lang} t={t} /></div> : null}
                  {offer === best ? <p className="text-sm text-slate">{t.product.bestHere}</p> : <div className="max-w-xs"><Buy offer={offer} lang={lang} t={t} count={count(offer)} /></div>}
                  <ReportForm target={{ type: "offer", id: offer.id }} t={report} />
                  <HideShop slug={offer.store_slug} name={offer.store_name} list={`/${lang}/hidden`} t={hideTexts(t)} />
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {product.description || product.sold_by || product.specs.length ? (
          <div className="min-w-0 space-y-6 lg:col-start-1 lg:row-start-2">
          {product.description || product.sold_by ? (
            <section aria-labelledby="about" className="space-y-2">
              <h2 id="about" className={HEADING}>{t.product.about}</h2>
              {product.sold_by ? <p className="text-sm text-slate">{t.product.ownListing}</p> : null}
              {product.description ? <p lang={langOf(product.description, lang)} className="max-w-prose whitespace-pre-line break-words">{product.description}</p> : null}
            </section>
          ) : null}

          {product.specs.length ? (
            <section aria-labelledby="specs" className="space-y-2">
              <h2 id="specs" className={HEADING}>{t.product.specs}</h2>
              <dl className="overflow-hidden rounded-card border border-line">
                {product.specs.map((spec) => (
                  <div key={spec.code} className="flex flex-wrap gap-x-4 px-4 py-2 odd:bg-mist">
                    <dt className="min-w-0 flex-1 basis-32 text-slate">{spec.name}</dt>
                    <dd className="min-w-0 flex-1 basis-32 font-semibold break-words">{spec.display}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ) : null}
          </div>
        ) : null}
      </div>

      {history.data ? <PriceHistoryChart history={history.data} lang={lang} t={t} /> : null}

      {realPhotos.length ? (
        <section aria-labelledby="real-photos" className="space-y-2">
          <h2 id="real-photos" className={HEADING}>{t.pictures.realPhotos}</h2>
          <p className="text-sm text-slate">{t.pictures.realPhotosLead}</p>
          <ul className="rail md:flex-wrap">
            {realPhotos.map((photo) => {
              const store = shopName(photo.store_slug);
              return (
                <li key={photo.id} className="w-28 space-y-1">
                  <a href={photo.main_url ?? undefined} className="flex h-28 w-28 items-center justify-center overflow-hidden rounded-card border border-line bg-white">
                    {/* eslint-disable-next-line @next/next/no-img-element -- a thumbnail within 320 px and 30 KB (D-062) */}
                    <img src={photo.thumb_url ?? undefined} alt={fill(t.pictures.realAlt, { name: product.name, store })} loading="lazy" className="h-full w-full object-contain" />
                  </a>
                  <p className="truncate text-xs text-slate">{fill(t.pictures.by, { store })}</p>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      <Questions product={product.slug} path={path} keep={keep.slice(0, -1)} offers={[...ranked, ...offers.offers]} {...asked} lang={lang} t={t} />

      <section aria-labelledby="reviews" className="space-y-3">
        <h2 id="reviews" className={HEADING}>{t.reviews.title}</h2>
        {rating ? <RatingSummary summary={rating} t={t} /> : null}
        {shown.length ? (
          <ul className="grid gap-3 lg:grid-cols-2">
            {shown.map((review) => (
              <ReviewItem
                key={review.id}
                review={review}
                lang={lang}
                t={t}
                shopName={shopName(review.store_slug)}
                shop={shops.get(review.store_slug)?.has_page ? "link" : "name"}
                report={<><HidePerson of={{ review_id: review.id }} list={`/${lang}/hidden`} t={hideTexts(t)} /><ReportForm target={{ type: "review", id: review.id }} writer="review_writer" t={report} /></>}
              />
            ))}
          </ul>
        ) : null}
        <p className="flex flex-wrap gap-4">
          {before ? <PageLink href={`${path}?${keep}#reviews`} className={LINK}>{t.reviews.newest}</PageLink> : null}
          {shown.length === REVIEWS_PER_PAGE ? (
            <PageLink href={`${path}?${keep}reviews=${shown[shown.length - 1]?.id}#reviews`} className={LINK}>{t.reviews.older}</PageLink>
          ) : null}
        </p>
      </section>

      <div className="flex flex-wrap items-start gap-x-6 border-t border-line pt-2">
        {origin ? <a href={`${path}/share`} className={LINK}><Icon d={SHARE} />{t.share.title}</a> : null}
        <ReportForm target={{ type: "product", id: product.id }} t={reportTexts(t, Boolean(product.sold_by))} />
        {best && ranked.length === 1 && !product.sold_by ? <ReportForm key={best.id} target={{ type: "offer", id: best.id }} t={report} /> : null}
        {best && ranked.length === 1 ? <HideShop slug={best.store_slug} name={best.store_name} list={`/${lang}/hidden`} t={hideTexts(t)} /> : null}
      </div>
    </div>
  );
}
