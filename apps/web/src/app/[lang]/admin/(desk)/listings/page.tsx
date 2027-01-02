import { notFound } from "next/navigation";

import { LiftHoldForm, TakeDownForm } from "@/components/admin/StaffActions";
import { More } from "@/components/More";
import { PageLink } from "@/components/PageLink";
import { ProductThumb } from "@/components/ProductThumb";
import { ShopWords } from "@/components/ShopWords";
import { ShowMore } from "@/components/ShowMore";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime, formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { staffTitled } from "@/lib/title";
import { BUTTON, CARD, FIELD, HEADING } from "@/lib/ui";
import { priced } from "@/lib/units";
import { langOf } from "@/lib/words-lang";

const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/;

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/listings">) => staffTitled(params, (t) => t.admin.navListings);

// Listing moderation (AD-03): take a live offer down with a reason, and lift a
// takedown deliberately (D-032). A takedown holds: the seller cannot relist
// the item until staff lift it, and lifting publishes nothing by itself.
/** So many at first, and with each "more" (D-193): what a shop has listed, and what is taken down. */
const STEP = 100;
const HELD_STEP = 200;

export default async function ListingsPage({ params, searchParams }: PageProps<"/[lang]/admin/listings">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const query = await searchParams;
  const raw = query.product;
  const many = askedMore(query.more, STEP), manyHeld = askedMore(query.held, HELD_STEP);
  const slug = (typeof raw === "string" ? raw : "").trim().toLowerCase();
  const api = await serverApi();
  const [held, offers, shopListings] = await Promise.all([
    api.GET("/api/v1/admin/offers/held", { params: { query: { limit: manyHeld + 1, lang } } }),
    SLUG.test(slug) ? api.GET("/api/v1/catalog/products/{slug}/offers", { params: { path: { slug } } }) : null,
    api.GET("/api/v1/admin/offers/listings", { params: { query: { limit: many + 1, lang } } }),
  ]);
  const a = t.admin;
  if (held.response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const text = { admin: a, apiErrors: t.apiErrors };
  const condition = (code: string) => (t.condition as Record<string, string>)[code] ?? code;
  const heldRows = found(held);
  const ownRows = found(shopListings);
  return (
    <div className="space-y-8">
      <h1 className="text-2xl font-extrabold">{a.listingsTitle}</h1>
      <section className="space-y-3">
        <h2 className={HEADING}>{a.findListingTitle}</h2>
        <form method="get" className="flex max-w-md flex-wrap items-end gap-2">
          <label className="flex-1 space-y-1">
            <span className="block text-sm font-semibold">{a.productSlug}</span>
            <input name="product" defaultValue={slug} required className={FIELD} />
          </label>
          <button type="submit" className={BUTTON}>{a.showOffers}</button>
        </form>
        {slug && !offers?.data ? <p role="alert" className="font-semibold text-clay">{a.productNotFound}</p> : null}
        {offers?.data && offers.data.offers.length === 0 ? <p className="text-slate">{a.noOffers}</p> : null}
        <ul className="space-y-3">
          {(offers?.data?.offers ?? []).map((offer) => (
            <li key={offer.id} className={`${CARD} space-y-2 p-4`}>
              <p className="font-semibold">{offer.store_name} · {condition(offer.condition)}</p>
              <p className="text-sm text-slate">{fill(a.price, { price: priced(formatPrice(offer.price_santim, lang), offer.unit, t.units) })}</p>
              <TakeDownForm offerId={offer.id} t={text} />
            </li>
          ))}
        </ul>
      </section>
      <section className="space-y-3">
        <h2 className={HEADING}>{a.heldTitle}</h2>
        {heldRows.length === 0 ? <p className="text-slate">{a.noHeld}</p> : null}
        <ul id="held" className="space-y-3">
          {heldRows.slice(0, manyHeld).map((offer) => (
            <li key={offer.id} className={`${CARD} space-y-2 p-4`}>
              <p className="font-bold wrap-anywhere"><ShopWords page={lang}>{offer.product_name}</ShopWords> <span className="font-normal text-slate">· {offer.variant_label}</span></p>
              <p className="text-sm text-slate">
                {offer.store_name} · {condition(offer.condition)} · {fill(a.price, { price: priced(formatPrice(offer.price_santim, lang), offer.unit, t.units) })}
              </p>
              <p className="text-sm">{fill(a.takenDown, { time: formatDateTime(offer.removed_by_staff_at, lang) })}{offer.reason ? ` · ${fill(a.heldReason, { reason: offer.reason })}` : ""}</p>
              <LiftHoldForm offerId={offer.id} t={text} />
            </li>
          ))}
        </ul>
        <ShowMore href={heldRows.length > manyHeld ? `/${lang}/admin/listings?held=${manyHeld / HELD_STEP}` : null} list="held" shown={Math.min(heldRows.length, manyHeld)} t={{ showMore: t.home.showMore, showingMore: t.home.showingMore }} />
      </section>
      {/* Shops' own listings go live at once and are looked at here, after the
          take-downs above (D-114, P-114-4). */}
      <section className="space-y-3">
        <h2 className={HEADING}>{a.shopListingsTitle}</h2>
        <p className="max-w-prose text-sm text-slate">{a.shopListingsLead}</p>
        {ownRows.length === 0 ? <p className="text-slate">{a.noShopListings}</p> : null}
        <ul id="shop-listings" className="space-y-3">
          {ownRows.slice(0, many).map((row) => (
            <li key={row.product_id} className={`${CARD} space-y-2 p-4`}>
              <div className="flex flex-wrap items-center gap-3">
                <ProductThumb url={row.thumb_url} size={48} />
                <div className="min-w-0 flex-1 basis-40">
                  <p lang={langOf(row.title, lang)} className="font-bold wrap-anywhere">{row.shown_to_buyers ? <PageLink href={`/${lang}/p/${row.slug}`} className="inline-flex min-h-12 items-center underline">{row.title}</PageLink> : row.title}</p>
                  <p className="text-sm text-slate">
                    {row.store_name} · {condition(row.condition)}{row.digital_delivery ? ` · ${t.digital[`badge_${row.digital_delivery}`]}` : ""} · {fill(a.price, { price: priced(formatPrice(row.price_santim, lang), row.unit, t.units) })} · {formatDateTime(row.created_at, lang)}
                  </p>
                  <p className="text-sm">
                    <span className={row.shown_to_buyers ? "font-semibold text-highland" : "text-slate"}>{row.shown_to_buyers ? a.listingLive : a.listingNotLive}</span>
                    {row.open_reports > 0 ? <span className="font-semibold text-clay"> · {fill(a.openReports, { count: row.open_reports })}</span> : null}
                  </p>
                </div>
              </div>
              {row.offer_status !== "removed" ? <TakeDownForm offerId={row.offer_id} t={text} /> : null}
            </li>
          ))}
        </ul>
        <More path={`/${lang}/admin/listings`} list="shop-listings" shown={Math.min(ownRows.length, many)} many={many} step={STEP} there={ownRows.length > many} t={t} />
      </section>
    </div>
  );
}
