import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { BillSummary, billDay, PaymentTerms } from "@/components/BillView";
import { serverApi } from "@/lib/api/server";
import { lastFreeDay, stillFree } from "@/lib/bills";
import { formatDate } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";

export const metadata: Metadata = { robots: { index: false } };

// The shop's monthly bills for MarkX's fee (D-116), once staff sent them:
// what is owed, by when, and how to pay MarkX. The owner and finance see
// them ("see statements", C.3); the API checks that again.
export default async function SellerBillsPage({ params }: PageProps<"/[lang]/seller/[sellerId]/bills">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const { data, response } = await api.GET("/api/v1/seller/{seller_id}/bills", { params: { path: { seller_id: sellerId } } });
  const s = t.seller;
  if (response.status === 403) return <p role="alert">{t.apiErrors.permission_denied}</p>;
  if (!data) notFound();
  const owed = data.bills.some((bill) => bill.status === "sent" && bill.total_santim > 0);
  // A founding shop (D-117): no fee on sales completed until its last free day.
  const freeUntil = data.founding_free_until;
  const free = freeUntil ? stillFree(freeUntil) : false;
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.billsTitle}</h1>
      <p className="max-w-prose text-slate">{s.billsLead}</p>
      {freeUntil ? (
        <p className={`rounded-card border bg-white p-4 ${free ? "border-highland font-semibold" : "border-line"}`}>
          {fill(free ? s.foundingFreeUntil : s.foundingFreeEnded, { date: formatDate(lastFreeDay(freeUntil), lang) })}
        </p>
      ) : null}
      {data.orders_paused_since ? (
        <p role="alert" className="rounded-card border border-clay bg-white p-4 font-semibold">{fill(s.ordersPaused, { date: billDay(data.orders_paused_since, lang) })}</p>
      ) : null}
      {data.bills.length === 0 ? <p className="text-slate">{s.billsNone}</p> : null}
      <ul className="space-y-3">
        {data.bills.map((bill) => (
          <li key={bill.id}>
            <Link href={`/${lang}/seller/${sellerId}/bills/${bill.id}`} className="block rounded-card border border-line bg-white p-4 hover:border-highland">
              <BillSummary bill={bill} lang={lang} t={t} />
              <span className="mt-1 block text-sm font-semibold underline">{s.billOpen}</span>
            </Link>
          </li>
        ))}
      </ul>
      <PaymentTerms terms={data} t={t} owed={owed} />
    </div>
  );
}
