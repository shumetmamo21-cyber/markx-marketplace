import { notFound } from "next/navigation";

import { Icon } from "@/components/Icon";
import { Note } from "@/components/Note";
import { NewBuyers } from "@/components/NewBuyers";
import { PageLink } from "@/components/PageLink";
import { ListingEditor } from "@/components/seller/ListingEditor";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatPrice } from "@/lib/format";
import { apiErrorText, fill, isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { listingState } from "@/lib/listing";
import { listingErrors } from "@/lib/listing-errors";
import { getMessages } from "@/lib/messages";
import { listingRules } from "@/lib/rules";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { howMany, priced } from "@/lib/units";
import { BUTTON, BUTTON_QUIET, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/listings/[productId]">) => shopTitled(params, (t) => t.listings.title);

// One of the shop's own listings (D-114): how buyers see it, its photos and
// words, and ending it. A digital item (D-115) also shows what its buyers
// get; when its file was refused right after the listing was made, the
// reason is shown here and the file is added below.
export default async function ListingPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/listings/[productId]">) {
  const { lang, sellerId, productId } = await params;
  if (!isLocale(lang) || !/^[0-9a-f-]{36}$/.test(productId)) notFound();
  const t = await getMessages(lang);
  const l = t.listings;
  const query = await searchParams;
  // "before": it was there already when it was sent again.
  const created = query.created === "1" ? l.published : query.created === "before" ? l.arrivedBefore : "";
  const fileRefused = typeof query.file === "string" && /^[a-z_]{1,64}$/.test(query.file) ? query.file : "";
  const refused = await shopRefuses(sellerId, "manage_offers");
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const api = await serverApi();
  const listing = allowed(await api.GET("/api/v1/seller/{seller_id}/listings/{product_id}", { params: { path: { seller_id: sellerId, product_id: productId }, query: { lang } } }));
  if (!listing) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const rules = (await api.GET("/api/v1/help", {})).data;
  const all = `/${lang}/seller/${sellerId}/listings`;
  const trades = !(await shopRefuses(sellerId, "manage_offers", true));
  const state = listingState(listing);
  const stateText = { live: l.live, hidden: l.hidden, ended: l.ended, takenDown: l.takenDown };
  // A new listing stands for buyers once its first photo has been made ready
  // (D-113), which takes a moment: that is said, not "not shown".
  const preparing = trades && state === "hidden" && listing.photos.some((photo) => photo.status === "processing") && !listing.photos.some((photo) => photo.status === "ready");
  return (
    <div className="max-w-2xl space-y-4">
      <p><PageLink href={all} className={LINK}><Icon d={BACK} className="h-4 w-4" />{l.title}</PageLink></p>
      <h1 lang={langOf(listing.title, lang)} className="text-2xl font-extrabold">{listing.title}</h1>
      {fileRefused ? (
        <Note tone="problem" role="alert" className="font-semibold text-clay">{fill(t.digital.fileProblem, { reason: apiErrorText(t, fileRefused) })}</Note>
      ) : created ? (
        <Note tone="good" role="status" className="font-semibold text-pine">{preparing ? `${created} ${l.publishedSoon}` : created}</Note>
      ) : null}
      {created && trades ? (
        // The next one, at once (D-147).
        <div className="flex flex-col gap-2 sm:flex-row">
          <PageLink href={`${all}/new?like=${listing.product_id}`} className={BUTTON}>{l.another}</PageLink>
          <PageLink href={`${all}/new`} className={BUTTON_QUIET}>{l.addNext}</PageLink>
        </div>
      ) : null}
      {trades ? null : <Note>{t.seller.offersHidden}</Note>}
      <p className="text-slate">
        {[
          listing.category_name,
          priced(formatPrice(listing.price_santim, lang), listing.unit, t.units),
          listing.digital_delivery
            ? t.digital[`badge_${listing.digital_delivery}`]
            : listing.made_to_order_days !== null ? fill(l.madeToOrderBadge, { days: listing.made_to_order_days }) : fill(l.inStock, { count: howMany(listing.available, listing.unit, t.units) }),
          listing.most_per_order !== null ? fill(t.seller.mostNow, { count: howMany(listing.most_per_order, listing.unit, t.units) }) : null,
          listing.choices?.length ? fill(t.sizes.several, { count: listing.choices.length }) : null,
          listing.handmade ? l.handmade : null,
        ].filter(Boolean).join(" · ")}
      </p>
      {trades ? <NewBuyers limits={rules ? { most: rules.guest_order_at_most_santim, more: rules.confirmed_order_at_most_santim } : null} santim={Math.max(listing.price_santim, ...(listing.choices ?? []).map((one) => one.price_santim))} lang={lang} t={t} /> : null}
      <p className={`font-semibold ${state === "live" ? "text-highland" : state === "takenDown" ? "text-clay" : "text-slate"}`}>{preparing ? l.preparing : stateText[state]}</p>
      {state === "live" ? <PageLink href={`/${lang}/p/${listing.slug}`} className={LINK}>{l.view}</PageLink> : null}
      <ListingEditor lang={lang} sellerId={sellerId} listing={listing} trades={trades} t={{ listings: listingRules(t.listings, rules), apiErrors: listingErrors(t), digital: t.digital, sizes: t.sizes, units: t.units }} />
    </div>
  );
}
