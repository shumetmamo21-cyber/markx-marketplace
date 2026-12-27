import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { serverApi } from "@/lib/api/server";
import { formatDate, formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/shops-to-call">) => staffTitled(params, (t) => t.admin.navToCall);

// The shops whose products are hidden, or will be within three days, because
// nobody confirmed their prices, and how to reach them (D-139). Staff call; only
// the shop confirms a price, so nothing here does.
export default async function ShopsToCallPage({ params }: PageProps<"/[lang]/admin/shops-to-call">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const { data, response } = await (await serverApi()).GET("/api/v1/admin/offers/shops-to-call", {});
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  if (!data) return <p role="alert" className="font-semibold text-clay">{t.apiErrors.unknown}</p>;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.toCallTitle}</h1>
      <p className="max-w-3xl text-sm text-slate">{fill(a.toCallLead, { days: data.limit_days, soon: data.soon_days })}</p>
      {data.shops.length === 0 ? <EmptyState title={fill(a.toCallNone, { soon: data.soon_days })} /> : (
        <ul className="space-y-3" data-shops-to-call="">
          {data.shops.map((shop) => (
            <li key={`${shop.seller_id}${shop.away_since ?? ""}`} className={`${CARD} space-y-1 p-4`}>
              <h2 className={`${HEADING} wrap-anywhere`}>{shop.store_name}</h2>
              {shop.away_since ? <p className="font-semibold text-clay">{fill(a.toCallAway, { date: formatDay(shop.away_since, lang) })}</p> : null}
              {shop.questions && shop.questions_since ? <p className="font-semibold text-clay">{fill(t.questions.toCall, { count: shop.questions, date: formatDay(shop.questions_since, lang) })}</p> : null}
              {shop.hidden && shop.hidden_from ? <p className="font-semibold text-clay">{fill(a.toCallHidden, { count: shop.hidden, date: formatDate(shop.hidden_from, lang) })}</p> : null}
              {shop.soon && shop.first_day ? <p className="font-semibold">{fill(a.toCallSoon, { count: shop.soon, date: formatDate(shop.first_day, lang) })}</p> : null}
              <p className="flex flex-wrap items-center gap-x-4">
                <a href={`tel:${shop.contact_phone}`} className={LINK}>{shop.contact_phone}</a>
                {shop.owner_name ? <span className="wrap-anywhere">{fill(a.toCallOwner, { name: shop.owner_name })}</span> : null}
                {shop.owner_on_telegram ? null : <span className="text-sm text-slate">{a.toCallNoTelegram}</span>}
              </p>
              <p className="text-sm text-slate">{shop.told_on ? fill(a.toCallTold, { date: formatDate(shop.told_on, lang) }) : a.toCallNotTold}</p>
            </li>
          ))}
        </ul>
      )}
      {data.more ? <p className="text-sm text-slate">{a.toCallMore}</p> : null}
    </div>
  );
}
