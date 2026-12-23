import Link from "next/link";
import { notFound } from "next/navigation";

import { serverApi } from "@/lib/api/server";
import type { components } from "@/lib/api/schema";
import { formatShare } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";

type Figures = components["schemas"]["WithoutSaleOut"];

// For each shop, how many of the orders it accepted lately ended without a
// sale, beside the same for all shops together (D-134).
export default async function WithoutSalePage({ params }: PageProps<"/[lang]/admin/without-sale">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const { data, response } = await (await serverApi()).GET("/api/v1/admin/orders/without-sale", {});
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  if (!data) return <p role="alert" className="font-semibold text-clay">{t.apiErrors.unknown}</p>;
  const of = (one: Figures) => fill(a.withoutSaleOf, { count: one.without_sale, accepted: one.accepted, share: one.share === null ? "–" : formatShare(one.share) });
  const how = (one: Figures) => fill(a.withoutSaleHow, { returned: one.returned, unmarked: one.not_marked });
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.withoutSaleTitle}</h1>
      <p className="max-w-3xl text-sm text-slate">{fill(a.withoutSaleLead, { days: data.days })}</p>
      {data.shops.length === 0 ? <p>{a.withoutSaleNone}</p> : (
        <>
          <section className="rounded-card border border-highland bg-white p-4" data-all-shops="">
            <h2 className="font-bold">{a.withoutSaleAll}</h2>
            <p className="text-lg font-semibold">{of(data.all_shops)}</p>
            <p className="text-sm text-slate">{how(data.all_shops)}</p>
          </section>
          <ul className="space-y-3">
            {data.shops.map((shop) => (
              <li key={shop.seller_id} className="rounded-card border border-line bg-white p-4">
                <Link href={`/${lang}/admin/sellers/${shop.seller_id}`} className="inline-flex min-h-12 items-center font-bold wrap-anywhere underline">{shop.trade_name}</Link>
                {/* Worse than all shops together: said by weight and colour, and by the order of the list. */}
                <p className={(shop.share ?? 0) > (data.all_shops.share ?? 0) ? "font-semibold text-clay" : ""}>{of(shop)}</p>
                <p className="text-sm text-slate">{how(shop)}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
