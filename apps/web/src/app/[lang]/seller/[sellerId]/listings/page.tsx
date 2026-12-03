import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ProductThumb } from "@/components/ProductThumb";
import { serverApi } from "@/lib/api/server";
import { formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { listingState } from "@/lib/listing";
import { getMessages } from "@/lib/messages";

export const metadata: Metadata = { robots: { index: false } };

// The shop's own listings of anything legal (D-114), newest first: what is
// live, what buyers cannot see and why, and what has ended.
export default async function SellerListingsPage({ params }: PageProps<"/[lang]/seller/[sellerId]/listings">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const listings = await api.GET("/api/v1/seller/{seller_id}/listings", { params: { path: { seller_id: sellerId }, query: { lang, limit: 200 } } });
  const l = t.listings;
  const rows = listings.data ?? [];
  const stateText = { live: l.live, hidden: l.hidden, ended: l.ended, takenDown: l.takenDown };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{l.title}</h1>
      <p className="max-w-prose text-slate">{l.lead}</p>
      <Link href={`/${lang}/seller/${sellerId}/listings/new`} className="inline-flex min-h-12 items-center rounded-card bg-highland px-5 font-bold text-white">{l.new}</Link>
      {rows.length === 0 ? <p className="text-slate">{l.empty}</p> : null}
      <ul className="space-y-3">
        {rows.map((row) => {
          const state = listingState(row);
          return (
            <li key={row.product_id} className="flex flex-wrap items-center gap-3 rounded-card border border-line bg-white p-3">
              <ProductThumb url={row.thumb_url} />
              <div className="min-w-0 flex-1 space-y-1">
                <p className="font-semibold">{row.title}</p>
                <p className="text-sm text-slate">
                  {[
                    formatPrice(row.price_santim, lang),
                    row.digital_delivery
                      ? t.digital[`badge_${row.digital_delivery}`]
                      : row.made_to_order_days !== null ? fill(l.madeToOrderBadge, { days: row.made_to_order_days }) : fill(l.inStock, { count: row.available }),
                    row.handmade ? l.handmade : null,
                  ].filter(Boolean).join(" · ")}
                </p>
                <p className={`text-sm font-semibold ${state === "live" ? "text-highland" : state === "takenDown" ? "text-clay" : "text-slate"}`}>{stateText[state]}</p>
              </div>
              <Link href={`/${lang}/seller/${sellerId}/listings/${row.product_id}`} className="inline-flex min-h-12 items-center rounded-card border border-highland px-4 font-semibold">{l.open}</Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
