import { notFound, redirect } from "next/navigation";

import { CheckInButton } from "@/components/CheckInButton";
import { EmptyState } from "@/components/EmptyState";
import { JustDone } from "@/components/JustDone";
import { Note } from "@/components/Note";
import { NotLoaded } from "@/components/NotLoaded";
import { Older } from "@/components/Older";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { SellerOfferRow } from "@/components/SellerOfferRow";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatPrice, timeAgo } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { pageBefore, pageOf, SHOP_PAGE } from "@/lib/orders-view";
import { shopRefuses } from "@/lib/session";
import { priceOfSizes } from "@/lib/sizes";
import { shopTitled } from "@/lib/title";
import { BUTTON, BUTTON_QUIET, LINK } from "@/lib/ui";
import { offerRowWords } from "@/lib/offer-words";
import { priced } from "@/lib/units";
import { OFFERS_ERRORS, withErrors } from "@/lib/page-errors";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/offers">) => shopTitled(params, (t) => t.seller.offersTitle);

// The newest first, as a shop finds what it has just added; the older ones page
// by page (D-124: before, the list ended at the fifty oldest without a word).
export default async function SellerOffersPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/offers">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const all = await getMessages(lang);
  // Only what can be refused here: with all of it the page was too heavy. And what the field for a price says.
  const less = withErrors(all, OFFERS_ERRORS);
  const { amount_unclear, amount_least } = all.apiErrors;
  const t = { ...less, apiErrors: { ...less.apiErrors, amount_unclear, amount_least } };
  const refused = await shopRefuses(sellerId, "manage_offers");
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const trades = !(await shopRefuses(sellerId, "manage_offers", true));
  const api = await serverApi();
  const path = { params: { path: { seller_id: sellerId } } };
  const before = pageBefore((await searchParams).before);
  const newest = `/${lang}/seller/${sellerId}/offers`;
  const [offers, dashboard, sends] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/offers", { params: { path: { seller_id: sellerId }, query: { lang, newest_first: true, before, limit: SHOP_PAGE + 1 } } }),
    api.GET("/api/v1/seller/{seller_id}/dashboard", path),
    api.GET("/api/v1/seller/{seller_id}/delivery", path),
  ]);
  const s = t.seller;
  const d = dashboard.data;
  const rows = allowed(offers);
  if (!rows) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const { page: list, older } = pageOf(rows, SHOP_PAGE);
  if (before && list.length === 0) redirect(newest);
  const rowText = offerRowWords(t);
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{s.offersTitle}</h1>
      <JustDone what="offer-added" words={s.offerAdded} />
      {trades ? (
        <>
          {d ? <p className="text-slate">{fill(s.counts, { active: d.active_offers, paused: d.paused_offers, stale: d.prices_to_confirm, low: d.low_stock_offers })}</p> : <NotLoaded t={t} />}
          <div className="flex flex-wrap items-center gap-3">
            <PageLink href={`/${lang}/seller/${sellerId}/offers/new`} className={BUTTON}>{s.navAddOffer}</PageLink>
            {/* Anything legal that is not in the catalogue (D-114). */}
            <PageLink href={`/${lang}/seller/${sellerId}/listings/new`} className={LINK}>{s.listItem}</PageLink>
            {/* For the shop's own channel, each morning (S-10, D-188). */}
            <PageLink href={`/${lang}/seller/${sellerId}/price-list`} className={BUTTON_QUIET}>{s.priceListTitle}</PageLink>
          </div>
          {list.length ? <CheckInButton sellerId={sellerId} label={s.checkIn} doneText={s.checkedIn} t={{ apiErrors: t.apiErrors }} /> : null}
          {/* What the number is, once for all rows (D-185). */}
          {list.some((offer) => !offer.made_to_order_days && !offer.digital_delivery) ? <p className="text-sm text-slate">{s.stockHint}</p> : null}
        </>
      ) : (
        // The API takes no change of a shop that is not active, and buyers see nothing of it.
        <Note>{list.length ? s.offersHidden : s.addWhenActive}</Note>
      )}
      {list.length === 0 ? <EmptyState title={s.noOffers} /> : null}
      <ul className="space-y-3">
        {list.map((offer) => (
          <SellerOfferRow
            key={offer.id}
            lang={lang}
            sellerId={sellerId}
            offer={offer}
            said={sends.data}
            hidden={trades ? null : t.listings.hidden}
            price={priced(priceOfSizes(offer, (santim) => formatPrice(santim, lang), t.card.from), offer.unit, t.units)}
            t={rowText}
            confirmedText={fill(s.confirmedAgo, { ago: timeAgo(offer.price_confirmed_at, lang) })}
            // A shop's own listing keeps its photos on its listing page (D-114).
            photosHref={offer.is_own_listing ? `/${lang}/seller/${sellerId}/listings/${offer.product_id}` : `/${lang}/seller/${sellerId}/photos/${offer.product_id}`}
          />
        ))}
      </ul>
      <Older list={s.offersTitle} newest={before ? newest : null} older={older ? `${newest}?before=${older}` : null} words={{ newest: t.orders.newest, older: s.olderOffers }} />
    </div>
  );
}
