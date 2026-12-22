import Link from "next/link";
import { notFound } from "next/navigation";

import { MarkBillPaidForm, SendBillForm } from "@/components/admin/StaffActions";
import { BillLines, BillSummary } from "@/components/BillView";
import { serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";

// One shop's bill (D-116): a draft is checked and sent; a sent bill with
// something to pay is marked paid when MarkX receives the money, which lifts
// any pause on the shop's new orders.
export default async function BillPage({ params }: PageProps<"/[lang]/admin/bills/[id]">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const me = await getMe();
  if (!me?.staff?.capabilities.includes("approve_money")) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const api = await serverApi();
  const { data } = await api.GET("/api/v1/admin/bills/{bill_id}", { params: { path: { bill_id: id } } });
  if (!data) notFound();
  const bill = data.bill;
  const text = { admin: a, apiErrors: t.apiErrors };
  return (
    <div className="max-w-3xl space-y-4">
      <p><Link href={`/${lang}/admin/bills`} className="font-semibold underline">{a.navBills}</Link></p>
      <p className="text-lg font-bold">{bill.shop_name}</p>
      <BillSummary bill={bill} lang={lang} t={t} heading="h1" />
      {bill.reminded_at ? <p className="text-sm">{fill(a.billReminded, { date: formatDay(bill.reminded_at, lang) })}</p> : null}
      {bill.paused_at && bill.status === "sent" ? <p role="status" className="font-semibold text-clay">{fill(a.billPausedShop, { date: formatDay(bill.paused_at, lang) })}</p> : null}
      <BillLines bill={bill} lang={lang} t={t} />
      {bill.status === "draft" ? (
        <section className="space-y-2 rounded-card border border-line bg-white p-4">
          <SendBillForm billId={bill.id} dueDays={data.due_days} t={text} />
        </section>
      ) : null}
      {bill.status === "sent" && bill.total_santim > 0 ? (
        <section className="space-y-2 rounded-card border border-line bg-white p-4">
          <h2 className="font-bold">{a.billMarkPaid}</h2>
          <MarkBillPaidForm billId={bill.id} t={text} />
        </section>
      ) : null}
    </div>
  );
}
