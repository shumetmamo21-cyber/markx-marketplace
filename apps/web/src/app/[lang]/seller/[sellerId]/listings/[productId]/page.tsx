import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ListingEditor } from "@/components/seller/ListingEditor";
import { serverApi } from "@/lib/api/server";
import { formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { listingState } from "@/lib/listing";
import { getMessages } from "@/lib/messages";

export const metadata: Metadata = { robots: { index: false } };

// One of the shop's own listings (D-114): how buyers see it, its photos and
// words, and ending it.
export default async function ListingPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/listings/[productId]">) {
  const { lang, sellerId, productId } = await params;
  if (!isLocale(lang) || !/^[0-9a-f-]{36}$/.test(productId)) notFound();
  const created = (await searchParams).created === "1";
  const t = await getMessages(lang);
  const api = await serverApi();
  const found = await api.GET("/api/v1/seller/{seller_id}/listings/{product_id}", { params: { path: { seller_id: sellerId, product_id: productId }, query: { lang } } });
  if (!found.data) notFound();
  const listing = found.data;
  const l = t.listings;
  const state = listingState(listing);
  const stateText = { live: l.live, hidden: l.hidden, ended: l.ended, takenDown: l.takenDown };
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <p><Link href={`/${lang}/seller/${sellerId}/listings`} className="inline-flex min-h-12 items-center font-semibold underline">{l.title}</Link></p>
      <h1 className="text-2xl font-extrabold">{listing.title}</h1>
      {created ? <p role="status" className="rounded-card border border-highland bg-mint p-3 font-semibold text-pine">{l.published}</p> : null}
      <p className="text-slate">
        {[
          listing.category_name,
          formatPrice(listing.price_santim, lang),
          listing.made_to_order_days !== null ? fill(l.madeToOrderBadge, { days: listing.made_to_order_days }) : fill(l.inStock, { count: listing.available }),
          listing.handmade ? l.handmade : null,
        ].filter(Boolean).join(" · ")}
      </p>
      <p className={`font-semibold ${state === "live" ? "text-highland" : state === "takenDown" ? "text-clay" : "text-slate"}`}>{stateText[state]}</p>
      {state === "live" ? <Link href={`/${lang}/p/${listing.slug}`} className="inline-flex min-h-12 items-center font-semibold underline">{l.view}</Link> : null}
      <ListingEditor lang={lang} sellerId={sellerId} listing={listing} t={{ listings: t.listings, apiErrors: t.apiErrors }} />
    </div>
  );
}
