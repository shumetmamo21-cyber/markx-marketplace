import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { BillLines, BillSummary, PaymentTerms } from "@/components/BillView";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";

export const metadata: Metadata = { robots: { index: false } };

// One monthly bill, line by line (D-116): each completed sale's fee, any fee
// taken back, any credit carried from an earlier bill, and how to pay.
export default async function SellerBillPage({ params }: PageProps<"/[lang]/seller/[sellerId]/bills/[billId]">) {
  const { lang, sellerId, billId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const { data, response } = await api.GET("/api/v1/seller/{seller_id}/bills/{bill_id}", {
    params: { path: { seller_id: sellerId, bill_id: billId } },
  });
  const s = t.seller;
  if (response.status === 403) return <p role="alert">{t.apiErrors.permission_denied}</p>;
  if (!data) notFound();
  const bill = data.bill;
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <p><Link href={`/${lang}/seller/${sellerId}/bills`} className="font-semibold underline">{s.navBills}</Link></p>
      <BillSummary bill={bill} lang={lang} t={t} heading="h1" />
      <BillLines bill={bill} lang={lang} t={t} />
      {bill.status === "sent" && bill.total_santim > 0 ? <PaymentTerms terms={data} t={t} /> : null}
    </div>
  );
}
