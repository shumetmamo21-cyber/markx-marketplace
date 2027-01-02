import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { Note } from "@/components/Note";
import { Older } from "@/components/Older";
import { PageLink } from "@/components/PageLink";
import { ProductThumb } from "@/components/ProductThumb";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { NEXT, PLUS } from "@/lib/icons";
import { listingState } from "@/lib/listing";
import { getMessages } from "@/lib/messages";
import { pageBefore, pageOf, SHOP_PAGE } from "@/lib/orders-view";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { BUTTON, BUTTON_QUIET, CARD, LINK } from "@/lib/ui";
import { howMany, priced } from "@/lib/units";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/listings">) => shopTitled(params, (t) => t.listings.title);

// The shop's own listings of anything legal (D-114), newest first and page by
// page: what is live, what buyers cannot see and why, and what has ended.
export default async function SellerListingsPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/listings">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const refused = await shopRefuses(sellerId, "manage_offers");
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const trades = !(await shopRefuses(sellerId, "manage_offers", true));
  const api = await serverApi();
  const before = pageBefore((await searchParams).before);
  const newest = `/${lang}/seller/${sellerId}/listings`;
  const listings = await api.GET("/api/v1/seller/{seller_id}/listings", { params: { path: { seller_id: sellerId }, query: { lang, before, limit: SHOP_PAGE + 1 } } });
  const l = t.listings;
  const all = allowed(listings);
  if (!all) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const { page: rows, older } = pageOf(all.map((row) => ({ ...row, id: row.product_id })), SHOP_PAGE);
  if (before && rows.length === 0) redirect(newest);
  const stateText = { live: l.live, hidden: l.hidden, ended: l.ended, takenDown: l.takenDown };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{l.title}</h1>
      <p className="max-w-prose text-slate">{l.lead}</p>
      {trades ? <p className="flex flex-wrap gap-2"><PageLink href={`/${lang}/seller/${sellerId}/listings/new`} className={BUTTON}>{l.new}</PageLink><PageLink href={`/${lang}/seller/${sellerId}/posts`} className={BUTTON_QUIET}>{t.posts.title}</PageLink></p> : <Note>{rows.length ? t.seller.offersHidden : t.seller.addWhenActive}</Note>}
      {rows.length === 0 ? <EmptyState title={l.empty} /> : null}
      <ul className="space-y-3">
        {rows.map((row) => {
          const state = listingState(row);
          return (
            <li key={row.product_id} className={`${CARD} hover:border-highland`}>
              <PageLink href={`/${lang}/seller/${sellerId}/listings/${row.product_id}`} className="group flex flex-wrap items-center gap-3 p-4">
                <ProductThumb url={row.thumb_url} />
                <div className="min-w-0 flex-1 basis-28 space-y-1">
                  <p lang={langOf(row.title, lang)} className="font-semibold wrap-anywhere group-hover:underline">{row.title}</p>
                  <p className="text-sm text-slate">
                    {[
                      priced(typeof row.price_from_santim === "number" ? fill(t.card.from, { price: formatPrice(row.price_from_santim, lang) }) : formatPrice(row.price_santim, lang), row.unit, t.units),
                      row.digital_delivery
                        ? t.digital[`badge_${row.digital_delivery}`]
                        : row.made_to_order_days !== null ? fill(l.madeToOrderBadge, { days: row.made_to_order_days }) : fill(l.inStock, { count: howMany(row.available, row.unit, t.units) }),
                      row.handmade ? l.handmade : null,
                    ].filter(Boolean).join(" · ")}
                  </p>
                  <p className={`text-sm font-semibold ${state === "live" ? "text-highland" : state === "takenDown" ? "text-clay" : "text-slate"}`}>{stateText[state]}</p>
                </div>
                <Icon d={NEXT} className="h-4 w-4 text-slate" />
              </PageLink>
              {/* Not after one that MarkX took down. */}
              {trades && state !== "takenDown" ? (
                <PageLink href={`${newest}/new?like=${row.product_id}`} className={`${LINK} px-4`}><Icon d={PLUS} className="h-4 w-4" />{l.another}<span className="sr-only" lang={langOf(row.title, lang)}>: {row.title}</span></PageLink>
              ) : null}
            </li>
          );
        })}
      </ul>
      <Older list={l.title} newest={before ? newest : null} older={older ? `${newest}?before=${older}` : null} words={{ newest: t.orders.newest, older: l.older }} />
    </div>
  );
}
