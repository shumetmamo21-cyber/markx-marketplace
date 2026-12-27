import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { AddToCart } from "@/components/AddToCart";
import { DigitalBuyerSteps } from "@/components/DigitalSteps";
import { Gallery } from "@/components/Gallery";
import { Icon } from "@/components/Icon";
import { PageForm } from "@/components/PageForm";
import { OpeningLine } from "@/components/OpeningLine";
import { PageLink } from "@/components/PageLink";
import { PriceHistoryChart } from "@/components/PriceHistoryChart";
import { ReportForm } from "@/components/ReportForm";
import { Questions, QUESTIONS_SHOWN } from "@/components/Questions";
import { RatingSummary, ReviewItem } from "@/components/Reviews";
import { addToCartLabels } from "@/lib/add-to-cart";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import type { RankedOffer, Zone } from "@/lib/api/types";
import { areaCode, one, productAddress } from "@/lib/browse";
import { formatCount, formatPrice, formatRating, timeAgo } from "@/lib/format";
import { around, fill, isLocale, type Locale, type Messages } from "@/lib/i18n";
import { CHECK, CLOCK, NEXT, PIN, SHARE, SHIELD, SHOP, STAR, TRUCK } from "@/lib/icons";
import { publicPage } from "@/lib/link-card";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { asScript, productFacts } from "@/lib/product-facts";
import { reportTexts } from "@/lib/report";
import { getSignedIn } from "@/lib/session";
import { publicOrigin } from "@/lib/share";
import { ifAnswered } from "@/lib/title";
import { BADGE, BUTTON_QUIET, CARD, CHIP, CHIP_CHOSEN, FIELD, HEADING, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";
import { versionShown } from "@/lib/versions";
import { zonesWithAreas } from "@/lib/zones";

const REVIEWS_PER_PAGE = 10;

async function load(lang: Locale, slug: string) {
  const api = await serverApi();
  return found(await api.GET("/api/v1/catalog/products/{slug}", { params: { path: { slug }, query: { lang } } }));
}

export async function generateMetadata({ params }: PageProps<"/[lang]/p/[slug]">): Promise<Metadata> {
  const { lang, slug } = await params;
  if (!isLocale(lang)) return {};
  const product = await ifAnswered(() => load(lang, slug));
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

type OfferProps = { offer: RankedOffer; lang: Locale; t: Messages };

/** Who sells it, and how far MarkX has checked them. */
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
      <p className="flex items-center gap-1 text-slate"><Icon d={CLOCK} className="h-4 w-4" />{fill(t.product.confirmed, { ago: timeAgo(offer.price_confirmed_at, lang) })}</p>
    </div>
  );
}

/** What it costs to get it to the buyer's area, as the API worked it out. */
function DeliveryFacts({ offer, area, lang, t }: OfferProps & { area: string }) {
  const p = t.product;
  if (offer.delivery_fee_santim === null) return <p>{fill(p.notDelivered, { area })}</p>;
  const words = { area, fee: formatPrice(offer.delivery_fee_santim, lang), hours: offer.delivery_promised_hours ?? 0 };
  return (
    <>
      <p>{fill(offer.delivery_fee_santim === 0 ? p.deliveredFree : p.deliveredTo, words)}</p>
      <p className="font-bold">{fill(p.totalToDoor, { price: formatPrice(offer.total_santim, lang) })}</p>
    </>
  );
}

function Buy({ offer, lang, t, bar = false }: OfferProps & { bar?: boolean }) {
  if (!offer.in_stock) return <p className="font-semibold text-clay">{t.product.outOfStock}</p>;
  // The line above it says why, and from when (D-171).
  if (offer.takes_orders === false) return <p className="font-semibold text-clay">{t.opening.notNow}</p>;
  return (
    // Each offer has a button of its own: what was said of one ("Added to your
    // cart") is not said of the next one looked at.
    <AddToCart
      key={offer.id}
      offerId={offer.id}
      cartHref={`/${lang}/cart`}
      labels={addToCartLabels(t)}
      note={offer.made_to_order_days != null ? { label: t.product.note, hint: t.product.noteHint } : undefined}
      price={bar ? formatPrice(offer.price_santim, lang) : undefined}
    />
  );
}

/** Delivery or collection (D-123): the buyer's area, what delivery there
 * costs and how long it takes, and whether the shop can be collected from. */
function Delivery({ best, zones, zone, area, path, variantId, lang, t }: { best: RankedOffer; zones: Zone[]; zone: string; area: string | null; path: string; variantId?: string; lang: Locale; t: Messages }) {
  const p = t.product;
  return (
    <section aria-labelledby="delivery" className={`space-y-3 p-4 text-sm ${CARD}`}>
      <h2 id="delivery" className="text-base font-bold">{p.deliveryTitle}</h2>
      <PageForm action={path} stay className="flex flex-wrap items-end gap-2">
        {variantId ? <input type="hidden" name="variant" value={variantId} /> : null}
        <label className="min-w-0 flex-1 basis-36 space-y-1">
          <span className="block font-semibold">{p.zone}</span>
          <select key={zone} name="zone" defaultValue={zone} autoComplete="off" className={FIELD}>
            <option value="">{t.search.anyZone}</option>
            {zones.map((z) => <option key={z.code} value={z.code}>{lang === "am" ? z.name_am : z.name_en}</option>)}
          </select>
        </label>
        <button type="submit" className={BUTTON_QUIET}>{p.zoneApply}</button>
      </PageForm>
      <div className="flex items-start gap-2">
        <Icon d={TRUCK} className="h-5 w-5 text-highland" />
        <div>{area ? <DeliveryFacts offer={best} area={area} lang={lang} t={t} /> : <p>{p.deliveryAsk}</p>}</div>
      </div>
      <p className="flex items-start gap-2">
        <Icon d={PIN} className="h-5 w-5 text-highland" />
        {best.offers_shop_collection ? p.collect : p.deliveryOnly}
      </p>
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
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
  const product = await load(lang, slug);
  if (product.slug !== slug) redirect(`/${lang}/p/${product.slug}`); // a merged product's old link

  const variants = product.variants.filter((variant) => variant.is_active);
  const wantedZone = areaCode(one(raw.zone));
  const before = one(raw.reviews);
  const api = await serverApi();
  // Every shop's offers of every version, and from them the version to show.
  const askOffers = (area?: string) => api.GET("/api/v1/catalog/products/{slug}/offers", { params: { path: { slug: product.slug }, query: { zone: area } } });
  const offered = async () => {
    const answer = await askOffers(wantedZone || undefined);
    // An area that is no longer served is as if none were chosen.
    const offers = found(wantedZone && answer.response.status === 404 ? await askOffers() : answer);
    const variant = versionShown(variants, offers.offers, one(raw.variant));
    // The price-history chart of this version (C-21): a failure leaves it out.
    const history = await api.GET("/api/v1/catalog/products/{slug}/price-history", { params: { path: { slug: product.slug }, query: { variant_id: variant?.id } } });
    return { offers, variant, history };
  };
  // What was asked about it, and what whoever reads this asked (D-172).
  const questions = async () => {
    const signedIn = await getSignedIn();
    const [standing, mine] = await Promise.all([
      api.GET("/api/v1/catalog/products/{slug}/questions", { params: { path: { slug: product.slug }, query: { limit: one(raw.questions) === "50" ? 50 : QUESTIONS_SHOWN } } }),
      signedIn ? api.GET("/api/v1/me/questions", { params: { query: { product: product.slug } } }) : null,
    ]);
    return { signedIn: signedIn !== null, standing: standing.data ?? [], mine: mine?.data ?? [] };
  };
  const [{ offers, variant, history }, zones, reviews, pictures, asked] = await Promise.all([
    offered(),
    api.GET("/api/v1/delivery/zones", {}),
    api.GET("/api/v1/catalog/products/{slug}/reviews", {
      params: { path: { slug: product.slug }, query: { lang, limit: REVIEWS_PER_PAGE, before: /^[0-9a-f-]{36}$/.test(before) ? before : undefined } },
    }),
    api.GET("/api/v1/catalog/products/{slug}/images", { params: { path: { slug: product.slug } } }),
    questions(),
  ]);
  const zone = offers.zone_code ?? "";
  const catalogue = (pictures.data?.catalogue ?? []).flatMap((p, index) => p.main_url && p.thumb_url
    ? [{ id: p.id, main: p.main_url, thumb: p.thumb_url, width: p.width, height: p.height, alt: fill(t.pictures.catalogueAlt, { name: product.name, number: index + 1 }) }]
    : []);
  const first = catalogue[0];
  const realPhotos = (pictures.data?.real_photos ?? []).filter((p) => p.main_url && p.thumb_url);
  const ranked = offers.offers.filter((offer) => offer.variant_id === variant?.id);
  const best = ranked.find((offer) => offer.is_default) ?? ranked[0];
  // A digital listing (D-115) has no delivery to compare and no handover to
  // check at: how buying it works is shown instead.
  const allDigital = ranked.length > 0 && ranked.every((offer) => offer.digital_delivery);
  const areas = zonesWithAreas(zones.data ?? []);
  const chosenZone = areas.find((z) => z.code === zone);
  const area = chosenZone ? (lang === "am" ? chosenZone.name_am : chosenZone.name_en) : null;
  // Every shop behind a review or a photo by its name, also one that does not
  // sell this version today; a link only while it has a page to open.
  const shops = new Map([...(pictures.data?.stores ?? []), ...(reviews.data?.stores ?? [])].map((shop) => [shop.slug, shop]));
  const shopName = (slug: string) => shops.get(slug)?.name ?? slug;
  const rating = reviews.data?.summary;
  const shown = reviews.data?.reviews ?? [];
  const origin = publicOrigin(process.env);
  const path = `/${lang}/p/${product.slug}`;
  const keep = `${variant ? `variant=${variant.id}&` : ""}${zone ? `zone=${zone}&` : ""}`;
  const report = reportTexts(t);

  // What search engines read of it (D-141): the page's own facts, so the offers it shows.
  const facts = origin ? productFacts({
    name: product.name, description: product.description || undefined, brand: product.brand?.name, url: `${origin}${path}`,
    pictures: catalogue.map((picture) => new URL(picture.main, origin).href), offers: ranked, rating,
  }) : null;

  return (
    <div className="space-y-8">
      {facts ? <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: asScript(facts) }} /> : null}
      {/* One column on a phone, in this order. On a wide screen the words and
          figures stand under the photos, and the buying beside them both. */}
      <div className="grid gap-x-8 gap-y-6 lg:grid-cols-2 lg:grid-rows-[auto_1fr]">
        <div className="min-w-0 space-y-2">
          <nav aria-label={t.search.category} className="-my-2 flex flex-wrap items-center gap-x-1 text-sm text-slate">
            <PageLink href={`/${lang}/c/${product.category.slug}`} className="inline-flex min-h-12 min-w-12 items-center hover:underline">{product.category.name}</PageLink>
            {product.brand ? <><Icon d={NEXT} className="h-3 w-3" /><span>{product.brand.name}</span></> : null}
          </nav>
          {first && lite ? (
            // Lite mode (C-12): one small picture, the rest as plain links.
            <section aria-label={t.pictures.title} className="space-y-2">
              <a href={first.main} className="flex h-28 w-28 items-center justify-center overflow-hidden rounded-card border border-line bg-white">
                {/* eslint-disable-next-line @next/next/no-img-element -- a thumbnail within 320 px and 30 KB (D-062) */}
                <img src={first.thumb} alt={first.alt} className="h-full w-full object-contain" />
              </a>
              {catalogue.length > 1 ? (
                <ul className="flex flex-wrap gap-x-4 text-sm">
                  {catalogue.slice(1).map((picture, index) => (
                    <li key={picture.id}><a href={picture.main} className={LINK}>{fill(t.lite.picture, { number: index + 2 })}</a></li>
                  ))}
                </ul>
              ) : null}
            </section>
          ) : first ? (
            <Gallery pictures={catalogue} t={{ title: t.pictures.title, of: t.pictures.of, before: t.pictures.before, after: t.pictures.after, picture: t.lite.picture }} />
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
              {ranked.length > 1 ? <a href="#offers" className={LINK}>{fill(t.product.toOffers, { count: ranked.length })}</a> : null}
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

          {best ? (
            <div className="space-y-1">
              <p className="price text-3xl">{formatPrice(best.price_santim, lang)}</p>
              {ranked.length > 1 && best.is_default ? (
                <p className={BADGE}>
                  {t.product.best}
                  {best.default_reason ? ` · ${best.default_reason === "lowest_total_delivered" ? t.product.bestReasonTotal : t.product.bestReasonPrice}` : ""}
                </p>
              ) : null}
            </div>
          ) : (
            <p className="rounded-card bg-mint p-4 font-semibold">{t.product.noOffers}</p>
          )}

          {variants.length > 1 ? (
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

          {best ? (
            <>
              <div>
                <OfferShop offer={best} lang={lang} t={t} />
                <OfferOpening offer={best} lang={lang} t={t} />
                <OfferTerms offer={best} lang={lang} t={t} />
              </div>
              <Buy offer={best} lang={lang} t={t} bar />
              {allDigital ? <DigitalBuyerSteps t={t.digital} />
                : best.in_stock && best.takes_orders !== false ? <Delivery best={best} zones={areas} zone={zone} area={area} path={path} variantId={variant?.id} lang={lang} t={t} />
                : null}
            </>
          ) : null}
        </div>

        {ranked.length > 1 ? (
          <section aria-labelledby="offers" className="min-w-0 space-y-3 lg:col-span-2 lg:row-start-3">
            <h2 id="offers" className={HEADING}>
              {t.product.offersTitle} <span className="font-normal text-slate">({fill(t.product.offersCount, { count: ranked.length })})</span>
            </h2>
            <ul className="grid gap-3 lg:grid-cols-2">
              {ranked.map((offer) => (
                <li key={offer.id} className={`space-y-3 rounded-card border bg-white p-4 shadow-card ${offer === best ? "border-highland" : "border-line"}`}>
                  <div className="flex flex-wrap items-start gap-x-3">
                    <div className="min-w-0 flex-1 basis-28"><OfferShop offer={offer} lang={lang} t={t} /></div>
                    <div className="ml-auto text-right">
                      <p className="price flex min-h-12 items-center justify-end text-xl">{formatPrice(offer.price_santim, lang)}</p>
                      {offer === best ? <p className={BADGE}>{t.product.best}</p> : null}
                    </div>
                  </div>
                  <OfferOpening offer={offer} lang={lang} t={t} />
                  <OfferTerms offer={offer} lang={lang} t={t} />
                  {area && offer.in_stock && !offer.digital_delivery ? <div className="text-sm"><DeliveryFacts offer={offer} area={area} lang={lang} t={t} /></div> : null}
                  {offer === best ? <p className="text-sm text-slate">{t.product.bestHere}</p> : <div className="max-w-xs"><Buy offer={offer} lang={lang} t={t} /></div>}
                  <ReportForm target={{ type: "offer", id: offer.id }} t={report} />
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
          {lite ? (
            // Lite mode (C-12): no strip of photos, each one a plain link.
            <ul className="flex flex-wrap gap-x-4 text-sm">
              {realPhotos.map((photo) => (
                <li key={photo.id}><a href={photo.main_url ?? undefined} className={`${LINK} wrap-anywhere`}>{fill(t.lite.photo, { store: shopName(photo.store_slug) })}</a></li>
              ))}
            </ul>
          ) : (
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
          )}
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
                report={<ReportForm target={{ type: "review", id: review.id }} t={report} />}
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
      </div>
    </div>
  );
}
