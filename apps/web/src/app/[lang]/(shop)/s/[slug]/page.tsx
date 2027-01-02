import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { DeliverTo } from "@/components/DeliverTo";
import { EmptyState } from "@/components/EmptyState";
import { HidePerson, HideShop } from "@/components/HideThis";
import { Icon } from "@/components/Icon";
import { OpeningLine } from "@/components/OpeningLine";
import { PageLink } from "@/components/PageLink";
import { ProductCard } from "@/components/ProductCard";
import { ReportForm } from "@/components/ReportForm";
import { ShopDelivery, whereItStands } from "@/components/ShopDelivery";
import { hiddenShop, ShopHidden } from "@/components/ShopHidden";
import { ShopSearch } from "@/components/ShopSearch";
import { ShowMore } from "@/components/ShowMore";
import { RatingSummary, ReviewItem } from "@/components/Reviews";
import { WeekTable } from "@/components/WeekTable";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { MOST_OTHERS, moreAsked, one, OTHERS_STEP } from "@/lib/browse";
import { formatCount, formatDay, formatRating, formatShare } from "@/lib/format";
import { myPlace } from "@/lib/here";
import { fill, isLocale, listed, type Messages } from "@/lib/i18n";
import { CHECK, PIN, SHARE, SHIELD, SHOP, STAR } from "@/lib/icons";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { placeName } from "@/lib/my-place";
import { hideTexts, reportTexts } from "@/lib/report";
import { publicOrigin } from "@/lib/share";
import { asked } from "@/lib/there";
import { ifAnswered } from "@/lib/title";
import { BUTTON_QUIET, CARD, HEADING, LINK, PRODUCT_GRID } from "@/lib/ui";

export async function generateMetadata({ params }: PageProps<"/[lang]/s/[slug]">): Promise<Metadata> {
  const { lang, slug } = await params;
  if (!isLocale(lang)) return {};
  const api = await serverApi();
  const store = (await ifAnswered(() => api.GET("/api/v1/catalog/stores/{slug}", { params: { path: { slug } } })))?.data;
  if (!store) return {};
  return publicPage({
    lang, t: await getMessages(lang), path: `/s/${store.slug}`, title: store.name, description: store.description || undefined,
    picture: store.logo_url ? `/api/v1/cards/stores/${store.slug}.jpg?v=${store.logo_url.replace(/[^0-9a-z]/gi, "").slice(-24)}` : undefined,
  });
}

// Judge a seller (blueprint I.5): the level and exactly what was checked,
// member since, completed orders, policies and offers. Numbers, not adjectives.
const REVIEWS_PER_PAGE = 10;

export default async function StorePage({ params, searchParams }: PageProps<"/[lang]/s/[slug]">) {
  const { lang, slug } = await params;
  if (!isLocale(lang)) notFound();
  const raw = await searchParams;
  const before = one(raw.reviews);
  // One more than is shown says whether there are more (D-179).
  const many = moreAsked(raw.more);
  const [t, api, mine] = await Promise.all([getMessages(lang), serverApi(), myPlace()]);
  const [store, prices, reviews] = await Promise.all([
    api.GET("/api/v1/catalog/stores/{slug}", { params: { path: { slug } } }),
    asked(mine?.zone, (zone) => api.GET("/api/v1/catalog/stores/{slug}/offers", { params: { path: { slug }, query: { lang, limit: many + 1, zone } } })),
    api.GET("/api/v1/catalog/stores/{slug}/reviews", {
      params: { path: { slug }, query: { lang, limit: REVIEWS_PER_PAGE, before: /^[0-9a-f-]{36}$/.test(before) ? before : undefined } },
    }),
  ]);
  const gone = hiddenShop(store.error);
  if (gone) return <ShopHidden shop={gone} lang={lang} t={t} />;
  const s = found(store);
  const priced = found(prices);
  const offers = priced.slice(0, many);
  const reportText = reportTexts(t);
  const rating = reviews.data?.summary;
  const shown = reviews.data?.reviews ?? [];
  const origin = publicOrigin(process.env);
  const checks = Object.entries(s.checks).filter(([, done]) => done).map(([key]) => key);
  // What MarkX saw of the shop, and how, is said as it was (D-180).
  const checkWords = (key: string) => (key === "shop_visited" && s.seen_how && s.seen_at
    ? fill(t.store[`seen_${s.seen_how}`], { date: formatDay(s.seen_at, lang) })
    : (t.store[`check_${key}` as keyof Messages["store"]] ?? key));
  const place = mine ? placeName(mine, lang) : null;
  const facts = [
    // Its own words stand here until it has said its hours itself (D-171).
    [t.store.hours, s.hours_said ? "" : s.working_hours],
    [t.store.areas, listed(s.areas_served, lang)],
    [t.store.returns, s.return_policy],
  ].filter(([, value]) => value);
  return (
    <div className="space-y-8">
      <DeliverTo place={mine} back={`/${lang}/s/${s.slug}`} lang={lang} t={t} />
      <header className="space-y-4 rounded-card bg-mint p-4 md:p-6">
        <div className="flex flex-wrap items-center gap-4">
          <span className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-card border border-line bg-white text-highland md:h-20 md:w-20">
            {s.logo_url ? (
              // eslint-disable-next-line @next/next/no-img-element -- the shop's own logo, drawn within 256 px and 40 KB (S-03, D-106)
              <img src={s.logo_url} alt={fill(t.store.logoAlt, { name: s.name })} width={80} height={80} className="h-full w-full object-contain" />
            ) : <Icon d={SHOP} className="h-9 w-9" />}
          </span>
          <div className="min-w-0 flex-1 basis-40 space-y-1">
            <h1 className="text-xl font-extrabold wrap-anywhere md:text-2xl">{s.name}</h1>
            <p className="flex flex-wrap items-center gap-x-3 text-sm">
              <span className="inline-flex items-center gap-1 font-semibold text-highland"><Icon d={SHIELD} />{fill(t.store.level, { level: s.verification_level })}</span>
              {rating?.count && rating.average != null ? (
                <a href="#reviews" className="inline-flex min-h-12 items-center gap-1 font-semibold hover:underline">
                  <Icon d={STAR} solid className="h-4 w-4 text-highland" />
                  <span className="sr-only">{fill(t.reviews.stars, { stars: formatRating(rating.average) })}</span>
                  <span aria-hidden="true">{formatRating(rating.average)}</span>
                  <span className="font-normal text-slate">({formatCount(rating.count)})</span>
                </a>
              ) : null}
            </p>
          </div>
        </div>
        <OpeningLine opening={s.opening} lang={lang} t={t.opening} />
        {s.description ? <p className="max-w-prose break-words">{s.description}</p> : null}
        <div className="flex flex-wrap items-center gap-x-4 text-sm">
          <span className="inline-flex items-center gap-1 wrap-anywhere"><Icon d={PIN} className="h-5 w-5 text-highland" />{s.shop_address} · {whereItStands(s.delivery, lang, t)}</span>
          {s.shop_latitude !== null && s.shop_longitude !== null && s.shop_latitude !== undefined && s.shop_longitude !== undefined ? (
            <a
              href={`https://www.openstreetmap.org/?mlat=${s.shop_latitude}&mlon=${s.shop_longitude}#map=18/${s.shop_latitude}/${s.shop_longitude}`}
              target="_blank"
              rel="noopener noreferrer"
              className={LINK}
            >
              {t.store.directions}
            </a>
          ) : null}
        </div>
      </header>

      <section aria-labelledby="offers" className="space-y-3">
        <h2 id="offers" className={HEADING}>{t.store.offers}</h2>
        {offers.length === 0 ? <EmptyState title={s.only_digital ? t.digital.shopNotHere : t.store.noOffers} /> : null}
        {priced.length > OTHERS_STEP ? <ShopSearch slug={s.slug} name={s.name} lang={lang} t={t} /> : null}
        <ul id="shop-offers" className={PRODUCT_GRID}>
          {offers.map((offer, index) => (
            <li key={offer.id}>
              {/* One card for each version it offers, at its own price; and one for a product in several sizes,
                  whose link chooses none of them (D-209). */}
              <ProductCard
                card={{ slug: offer.product_slug, name: offer.product_name, thumb_url: offer.thumb_url, min_price_santim: offer.price_santim }}
                facts={{
                  takes_orders: offer.takes_orders, orders_from: offer.opening?.orders_from ?? null,
                  unit: offer.unit, price_santim: offer.in_stock ? offer.price_santim : null, prices_differ: false, price_from: offer.prices_differ, price_is_fresh: offer.price_is_fresh, variant_id: offer.comes_in ? null : offer.variant_id,
                  store_slug: offer.store_slug, store_name: offer.store_name, store_level: offer.seller_verification_level, other_shops: 0,
                  is_digital: Boolean(offer.digital_delivery), door_fee_santim: offer.delivery_fee_santim ?? null, door_hours: offer.delivery_promised_hours ?? null,
                  fetch_there: offer.in_the_same_town && offer.offers_shop_collection, not_sent_there: true, rating_average: offer.rating_average, rating_count: offer.rating_count,
                }}
                version={[offer.variant_label, t.condition[offer.condition as keyof Messages["condition"]] ?? offer.condition].filter(Boolean).join(" · ")}
                place={place}
                lang={lang}
                t={t}
                eager={index < 2}
              />
            </li>
          ))}
        </ul>
        <ShowMore href={priced.length > many && many < MOST_OTHERS ? `/${lang}/s/${s.slug}?more=${many / OTHERS_STEP}` : null} list="shop-offers" shown={offers.length} t={t.home} />
        {/* No page grows without an end: the search in this shop has the others too (D-193). */}
        {priced.length > many && many >= MOST_OTHERS ? (
          <div className="space-y-3 pt-4">
            <p>{t.store.searchEnd}</p>
            <PageLink href={`/${lang}/s/${s.slug}/search`} className={`${BUTTON_QUIET} w-full`}>{t.store.searchAll}</PageLink>
          </div>
        ) : null}
      </section>

      <section aria-labelledby="track" className="grid gap-3 md:grid-cols-2">
        <div className={`space-y-2 p-4 text-sm ${CARD}`}>
          <h2 id="track" className="text-base font-bold">{fill(t.store.trackTitle, { days: s.figures_days })}</h2>
          {s.confirmation_share === null && s.delivery_success_share === null ? (
            <p className="text-slate">{t.store.noTrack}</p>
          ) : (
            <ul className="space-y-1">
              {s.confirmation_share !== null ? <li>{fill(t.store.confirmShare, { share: formatShare(s.confirmation_share) })}</li> : null}
              {s.median_minutes_to_confirm !== null ? <li>{s.median_minutes_to_confirm < 1 ? t.store.confirmTimeFast : fill(t.store.confirmTime, { minutes: Math.round(s.median_minutes_to_confirm) })}</li> : null}
              {s.delivery_success_share !== null ? <li>{fill(t.store.deliveryShare, { share: formatShare(s.delivery_success_share) })}</li> : null}
            </ul>
          )}
          <p className="text-slate">
            {fill(t.store.memberSince, { date: formatDay(s.member_since, lang) })} · {fill(t.store.completed, { count: formatCount(s.completed_orders) })}
          </p>
        </div>
        {checks.length ? (
          <div className={`space-y-2 p-4 text-sm ${CARD}`}>
            <h2 className="text-base font-bold">{t.store.checked}</h2>
            <ul className="grid gap-1 sm:grid-cols-2">
              {checks.map((key) => (
                <li key={key} className="flex items-start gap-2">
                  <Icon d={CHECK} className="h-5 w-5 shrink-0 text-highland" />
                  <span className="min-w-0 wrap-anywhere">{checkWords(key)}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <section aria-labelledby="sends" className={`space-y-2 p-4 text-sm ${CARD} md:max-w-md`}>
        <h2 id="sends" className="text-base font-bold">{t.sends.title}</h2>
        <ShopDelivery said={s.delivery} lang={lang} t={t} />
      </section>

      {s.week_hours ? (
        <section aria-labelledby="week" className={`space-y-2 p-4 text-sm ${CARD} md:max-w-md`}>
          <h2 id="week" className="text-base font-bold">{t.hours.title}</h2>
          <WeekTable week={s.week_hours} lang={lang} t={t.hours} />
        </section>
      ) : null}

      {facts.length ? (
        <dl className="grid gap-3 md:grid-cols-3">
          {facts.map(([label, value]) => (
            <div key={label} className={`p-4 ${CARD}`}>
              <dt className="text-sm text-slate">{label}</dt>
              <dd className="font-semibold break-words">{value}</dd>
            </div>
          ))}
        </dl>
      ) : null}

      <section aria-labelledby="reviews" className="space-y-3">
        <h2 id="reviews" className={HEADING}>{t.reviews.storeTitle}</h2>
        {rating ? <RatingSummary summary={rating} t={t} /> : null}
        {shown.length ? (
          <ul className="grid gap-3 lg:grid-cols-2">
            {shown.map((review) => (
              <ReviewItem
                key={review.id}
                review={review}
                lang={lang}
                t={t}
                shopName={s.name}
                report={<><HidePerson of={{ review_id: review.id }} list={`/${lang}/hidden`} t={hideTexts(t)} /><ReportForm target={{ type: "review", id: review.id }} writer="review_writer" t={reportText} /></>}
              />
            ))}
          </ul>
        ) : null}
        <p className="flex flex-wrap gap-4">
          {before ? <PageLink href={`/${lang}/s/${s.slug}#reviews`} className={LINK}>{t.reviews.newest}</PageLink> : null}
          {shown.length === REVIEWS_PER_PAGE ? (
            <PageLink href={`/${lang}/s/${s.slug}?reviews=${shown[shown.length - 1]?.id}#reviews`} className={LINK}>{t.reviews.older}</PageLink>
          ) : null}
        </p>
      </section>

      <div className="flex flex-wrap items-start gap-x-6 border-t border-line pt-2">
        {origin ? <PageLink href={`/${lang}/s/${s.slug}/share`} className={LINK}><Icon d={SHARE} />{t.share.title}</PageLink> : null}
        <ReportForm target={{ type: "store", slug: s.slug }} t={reportText} />
        <HideShop slug={s.slug} name={s.name} list={`/${lang}/hidden`} t={hideTexts(t)} />
      </div>
    </div>
  );
}
