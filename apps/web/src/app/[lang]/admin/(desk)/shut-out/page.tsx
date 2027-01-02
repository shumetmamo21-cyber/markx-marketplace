import Link from "next/link";
import { notFound } from "next/navigation";

import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { titled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/shut-out">) => titled(params, (t) => t.refusing.staffTitle);

// Buyers from whom several shops take no orders, and shops that shut out many (D-216). Nothing follows from
// it by itself: staff look at it, and talk to both sides.
export default async function ShutOutPage({ params }: PageProps<"/[lang]/admin/shut-out">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, api] = await Promise.all([getMessages(lang), serverApi()]);
  const answer = await api.GET("/api/v1/admin/buyers-refused", {});
  if (answer.response.status === 403) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const all = found(answer);
  const r = t.refusing;
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{r.staffTitle}</h1>
      <p className="max-w-prose text-slate">{r.staffLead}</p>
      <section aria-labelledby="buyers" className="space-y-3">
        <h2 id="buyers" className={HEADING}>{fill(r.staffBuyers, { count: all.by_shops })}</h2>
        {all.buyers.length ? (
          <ul className="space-y-3">
            {all.buyers.map((one, at) => (
              <li key={at} className={`${CARD} space-y-2 p-4`}>
                <p className="font-semibold"><bdi dir="ltr">{one.phone ?? r.staffUnknown}</bdi> · {fill(r.staffLast, { date: formatDay(one.last_at, lang) })}</p>
                <p className="flex flex-wrap gap-x-4">{one.shops.map((shop) => <Link key={shop.store_slug} href={`/${lang}/s/${shop.store_slug}`} className={LINK}>{shop.store_name}</Link>)}</p>
                <p className="flex flex-wrap gap-x-4">{[...new Set(one.orders)].map((code) => <Link key={code} href={`/${lang}/admin/orders?code=${code}`} className={LINK}>{fill(t.orders.code, { code })}</Link>)}</p>
              </li>
            ))}
          </ul>
        ) : <p>{r.staffNone}</p>}
      </section>
      <section aria-labelledby="shops" className="space-y-3">
        <h2 id="shops" className={HEADING}>{fill(r.staffShops, { count: all.of_buyers, days: all.days })}</h2>
        {all.shops.length ? (
          <ul className="space-y-3">
            {all.shops.map((one) => (
              <li key={one.seller_id} className={`${CARD} flex flex-wrap items-center gap-x-4 p-4`}>
                <Link href={`/${lang}/admin/sellers/${one.seller_id}`} className={LINK}>{one.store_name}</Link>
                <span>{fill(r.staffCount, { count: one.buyers })}</span>
              </li>
            ))}
          </ul>
        ) : <p>{r.staffNone}</p>}
      </section>
    </div>
  );
}
