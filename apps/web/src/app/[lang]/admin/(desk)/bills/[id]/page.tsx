import { notFound } from "next/navigation";

import { MarkBillPaidForm, SendBillForm } from "@/components/admin/StaffActions";
import { BillLines, BillSummary } from "@/components/BillView";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/bills/[id]">) => staffTitled(params, (t) => t.admin.navBills);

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
  const data = found(await api.GET("/api/v1/admin/bills/{bill_id}", { params: { path: { bill_id: id } } }));
  const bill = data.bill;
  const text = { admin: a, apiErrors: t.apiErrors };
  return (
    <div className="max-w-3xl space-y-4">
      <p><PageLink href={`/${lang}/admin/bills`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{a.navBills}</PageLink></p>
      <p className="text-lg font-bold wrap-anywhere">{bill.shop_name}</p>
      <BillSummary bill={bill} lang={lang} t={t} heading="h1" />
      {bill.reminded_at ? <p className="text-sm">{fill(a.billReminded, { date: formatDay(bill.reminded_at, lang) })}</p> : null}
      {bill.paused_at && bill.status === "sent" ? <p role="status" className="font-semibold text-clay">{fill(a.billPausedShop, { date: formatDay(bill.paused_at, lang) })}</p> : null}
      <BillLines bill={bill} lang={lang} t={t} />
      {bill.status === "draft" ? (
        <section className={`${CARD} space-y-2 p-4`}>
          <SendBillForm billId={bill.id} dueDays={data.due_days} t={text} />
        </section>
      ) : null}
      {bill.status === "sent" && bill.total_santim > 0 ? (
        <section className={`${CARD} space-y-2 p-4`}>
          <h2 className={HEADING}>{a.billMarkPaid}</h2>
          <MarkBillPaidForm billId={bill.id} t={text} />
        </section>
      ) : null}
    </div>
  );
}
