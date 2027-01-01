import { notFound } from "next/navigation";

import { AmountLine } from "@/components/AmountLine";
import { BillPayments, BillSummary, PaymentTerms } from "@/components/BillView";
import { Note } from "@/components/Note";
import { NotLoaded } from "@/components/NotLoaded";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed, tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatMonth, lastFreeDay, monthAfter, stillFree } from "@/lib/bills";
import { formatDate, formatDay, formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { shopTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/bills">) => shopTitled(params, (t) => t.seller.billsTitle);

// The shop's monthly bills for MarkX's fee (D-116), once staff sent them:
// what is owed, by when, and how to pay MarkX. The owner and finance see
// them ("see statements", C.3); the API checks that again.
export default async function SellerBillsPage({ params }: PageProps<"/[lang]/seller/[sellerId]/bills">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const path = { params: { path: { seller_id: sellerId } } };
  const [bills, summary] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}/bills", path),
    // This month's fee so far, which no bill has yet: the overview shows it too.
    tried(api.GET("/api/v1/seller/{seller_id}/summary", path)),
  ]);
  const data = allowed(bills);
  const s = t.seller;
  if (!data) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const owed = data.bills.some((bill) => bill.status === "sent" && bill.total_santim > 0);
  // A founding shop (D-117): no fee on sales completed until its last free day.
  const freeUntil = data.founding_free_until;
  const free = freeUntil ? stillFree(freeUntil) : false;
  const fees = summary.data?.fees;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{s.billsTitle}</h1>
      <p className="max-w-prose text-slate">{s.billsLead}</p>
      {freeUntil ? (
        <Note tone={free ? "good" : "plain"} className={free ? "font-semibold" : ""}>
          {fill(free ? s.foundingFreeUntil : s.foundingFreeEnded, { date: formatDate(lastFreeDay(freeUntil), lang) })}
        </Note>
      ) : null}
      {data.orders_paused_since ? (
        <Note tone="problem" role="alert" className="font-semibold">{fill(s.ordersPaused, { date: formatDay(data.orders_paused_since, lang) })}</Note>
      ) : null}
      {/* What several unpaid bills come to, as the overview says it. */}
      {fees && fees.bills_to_pay > 1 && fees.due_at ? (
        <div className={`${CARD} space-y-1 p-4`}>
          <AmountLine label={s.toPayTogether} amount={formatPrice(fees.to_pay_santim, lang)} sum="part" />
          <p className="text-sm text-slate">{fill(s.toPayFirstBy, { count: fees.bills_to_pay, date: formatDay(fees.due_at, lang) })}</p>
        </div>
      ) : null}
      {summary.data && fees ? (
        <div className={`${CARD} space-y-1 p-4`}>
          <AmountLine label={formatMonth(summary.data.month, lang)} amount={formatPrice(fees.month_santim, lang)} sum="part" />
          <p className="text-sm text-slate">{s.feesMonthNote}</p>
        </div>
      ) : <NotLoaded t={t} />}
      {data.bills.length === 0 ? (
        <p className="text-slate">{freeUntil && free ? fill(s.billsNoneFree, { date: formatDate(lastFreeDay(freeUntil), lang), month: formatMonth(monthAfter(lastFreeDay(freeUntil)), lang) }) : s.billsNone}</p>
      ) : null}
      <ul className="space-y-3">
        {data.bills.map((bill) => (
          <li key={bill.id}>
            <div className={`${CARD} space-y-3 p-4 hover:border-highland`}>
              <PageLink href={`/${lang}/seller/${sellerId}/bills/${bill.id}`} className="block">
                <BillSummary bill={bill} lang={lang} t={t} />
                <span className="mt-1 block text-sm font-semibold underline">{bill.status === "sent" && bill.total_santim > 0 && !bill.claim ? t.billPay.open : s.billOpen}</span>
              </PageLink>
              <BillPayments bill={bill} lang={lang} t={t} />
            </div>
          </li>
        ))}
      </ul>
      <PaymentTerms terms={data} t={t} owed={owed} />
    </div>
  );
}
