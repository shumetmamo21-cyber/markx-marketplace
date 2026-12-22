import { notFound } from "next/navigation";

import { CheckInButton } from "@/components/CheckInButton";
import { EmptyState } from "@/components/EmptyState";
import { JustDone } from "@/components/JustDone";
import { Note } from "@/components/Note";
import { NotLoaded } from "@/components/NotLoaded";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { SellerOfferRow } from "@/components/SellerOfferRow";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatPrice, timeAgo } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { BUTTON, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/offers">) => shopTitled(params, (t) => t.seller.offersTitle);

export default async function SellerOffersPage({ params }: PageProps<"/[lang]/seller/[sellerId]/offers">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const refused = await shopRefuses(sellerId, "manage_offers");
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const trades = !(await shopRefuses(sellerId, "manage_offers", true));
  const [api, lite] = await Promise.all([serverApi(), isLite()]);
  const path = { params: { path: { seller_id: sellerId } } };
  const [offers, dashboard] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/offers", { params: { path: { seller_id: sellerId }, query: { lang } } }),
    api.GET("/api/v1/seller/{seller_id}/dashboard", path),
  ]);
  const s = t.seller;
  const d = dashboard.data;
  const list = allowed(offers);
  if (!list) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const rowText = { seller: s, condition: t.condition, apiErrors: t.apiErrors, digital: t.digital };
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
          </div>
          {list.length ? <CheckInButton sellerId={sellerId} label={s.checkIn} doneText={s.checkedIn} t={{ apiErrors: t.apiErrors }} /> : null}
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
            sellerId={sellerId}
            offer={offer}
            hidden={trades ? null : t.listings.hidden}
            price={formatPrice(offer.price_santim, lang)}
            lite={lite}
            t={rowText}
            confirmedText={fill(s.confirmedAgo, { ago: timeAgo(offer.price_confirmed_at, lang) })}
            // A shop's own listing keeps its photos on its listing page (D-114).
            photosHref={offer.is_own_listing ? `/${lang}/seller/${sellerId}/listings/${offer.product_id}` : `/${lang}/seller/${sellerId}/photos/${offer.product_id}`}
          />
        ))}
      </ul>
    </div>
  );
}
