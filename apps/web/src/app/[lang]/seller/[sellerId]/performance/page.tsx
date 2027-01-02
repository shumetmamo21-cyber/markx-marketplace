import { notFound } from "next/navigation";

import { More } from "@/components/More";
import { NotLoaded } from "@/components/NotLoaded";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { Tabs } from "@/components/Tabs";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatMonth } from "@/lib/bills";
import { figureSize } from "@/lib/figure";
import { formatDate, formatPrice, formatRating, formatShare } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { shopTitled } from "@/lib/title";
import { CARD, HEADING } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/performance">) => shopTitled(params, (t) => t.seller.performanceTitle);

const PERIODS = [7, 30, 90] as const;
/** So many weekly messages at first, and with each "more" (D-193). */
const STEP = 12;

// How the shop is doing (blueprint S-26, K.5; D-073): this month's sales, the
// number that the overview's tile shows and that leads here (D-124), the API's
// figures for 7, 30 or 90 days, and the weekly messages it sent. Nothing is
// computed here.
export default async function SellerPerformancePage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/performance">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const { days: raw, more } = await searchParams;
  const many = askedMore(more, STEP);
  const days = PERIODS.find((p) => String(p) === (Array.isArray(raw) ? raw[0] : raw)) ?? 30;
  const t = await getMessages(lang);
  const api = await serverApi();
  const path = { seller_id: sellerId };
  const [figures, summary, weekly] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/performance", { params: { path, query: { days } } }),
    api.GET("/api/v1/seller/{seller_id}/summary", { params: { path } }),
    api.GET("/api/v1/seller/{seller_id}/weekly-reports", { params: { path, query: { limit: many + 1 } } }),
  ]);
  const s = t.seller;
  const f = allowed(figures);
  if (!f) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const month = summary.data;
  const share = (value: number | null | undefined) => (value === null || value === undefined ? s.perfNone : formatShare(value));
  const tiles: [string, string | number][] = [
    [s.perfReceived, f.orders_received],
    [s.perfConfirmed, f.orders_confirmed],
    [s.perfDeclined, f.orders_declined],
    [s.perfUnanswered, f.orders_unanswered],
    [s.perfCancelled, f.orders_cancelled_by_buyer],
    [s.perfCancelledUnfulfilled, f.orders_cancelled_unfulfilled],
    [s.perfConfirmShare, share(f.confirmation_share)],
    [s.perfMedianConfirm, f.median_minutes_to_confirm === null || f.median_minutes_to_confirm === undefined ? s.perfNone : fill(s.perfMinutes, { minutes: Math.round(f.median_minutes_to_confirm) })],
    [s.perfDelivered, f.delivered],
    [s.perfDeliveryFailed, f.delivery_failed],
    [s.perfDeliveryShare, share(f.delivery_success_share)],
    [s.perfCompleted, f.completed],
    [s.perfCompletedValue, formatPrice(f.completed_value_santim, lang)],
    [s.perfProblems, f.problems_reported],
    [s.perfSettled, f.problems_settled],
    [s.perfRefunded, f.refunded],
    [s.perfGivenBack, formatPrice(f.given_back_santim ?? 0, lang)],
    [s.perfNewReviews, f.new_reviews],
    [s.perfRating, f.rating_average === null || f.rating_average === undefined ? s.perfNone : `${formatRating(f.rating_average)} (${f.rating_count})`],
    [s.perfOffers, f.active_offers],
    [s.perfStale, f.prices_to_confirm],
    [s.perfLowStock, f.low_stock_offers],
  ];
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{s.performanceTitle}</h1>
      <p className="max-w-prose text-slate">{s.performanceLead}</p>
      {month?.sales ? (
        <section aria-labelledby="this-month" className={`${CARD} p-4`}>
          <h2 id="this-month" className="font-semibold">{s.salesMonth}</h2>
          <p className="price text-2xl">{formatPrice(month.sales.value_santim, lang)}</p>
          <p className="text-sm text-slate">{fill(s.salesNote, { month: formatMonth(month.month, lang), count: month.sales.completed })}</p>
        </section>
      ) : month ? null : <NotLoaded t={t} />}
      <Tabs label={s.performanceTitle} tabs={PERIODS.map((p) => ({ href: `/${lang}/seller/${sellerId}/performance?days=${p}`, text: fill(s.performanceDays, { days: p }), here: p === days }))} />
      <div className="@container">
        <dl className="grid gap-3 @min-[17rem]:grid-cols-2 @xl:grid-cols-3 @3xl:grid-cols-4">
          {tiles.map(([label, value]) => (
            <div key={label} className={`${CARD} p-3`}>
              <dt className="text-sm text-slate">{label}</dt>
              <dd className={`font-extrabold ${figureSize(String(value))}`}>{value}</dd>
            </div>
          ))}
        </dl>
      </div>
      <section aria-labelledby="weekly" className="space-y-2">
        <h2 id="weekly" className={HEADING}>{s.weeklyTitle}</h2>
        {!weekly.data ? <NotLoaded t={t} /> : weekly.data.length === 0 ? <p className="text-slate">{s.weeklyNone}</p> : null}
        <ul id="weekly-messages" className="space-y-1">
          {(weekly.data ?? []).slice(0, many).map((report) => (
            <li key={report.id} className={`${CARD} p-4 text-sm`}>
              {fill(s.weeklyLine, { date: formatDate(report.week_start, lang), received: report.figures.orders_received, completed: report.figures.completed, problems: report.figures.problems_reported })}
            </li>
          ))}
        </ul>
        <More path={`/${lang}/seller/${sellerId}/performance`} query={{ days: String(days) }} list="weekly-messages" shown={Math.min(weekly.data?.length ?? 0, many)} many={many} step={STEP} there={(weekly.data?.length ?? 0) > many} t={t} />
      </section>
    </div>
  );
}
