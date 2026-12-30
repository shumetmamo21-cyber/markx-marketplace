import { notFound } from "next/navigation";

import { BillNumber, MoreTime, ShopSaid } from "@/components/BillPaid";
import { BillLines, BillPayments, BillSummary, PaymentTerms } from "@/components/BillView";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { SayPaid } from "@/components/SayPaid";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { sayPaidWords } from "@/lib/bill-pay-words";
import { addisDay, formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { shopTitled } from "@/lib/title";
import { CARD, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/bills/[billId]">) => shopTitled(params, (t) => t.seller.billsTitle);

// One monthly bill (D-116): how much, until when, where to pay and with which number, "I have paid"
// and what came of it (D-175); then line by line each completed sale's fee, any fee taken back and
// any credit carried from an earlier bill.
export default async function SellerBillPage({ params }: PageProps<"/[lang]/seller/[sellerId]/bills/[billId]">) {
  const { lang, sellerId, billId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const data = allowed(await api.GET("/api/v1/seller/{seller_id}/bills/{bill_id}", {
    params: { path: { seller_id: sellerId, bill_id: billId } },
  }));
  const s = t.seller;
  if (!data) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const bill = data.bill;
  const asks = bill.status === "sent" && bill.total_santim > 0;
  // One that has stopped them already says so above.
  const terms = { terms: data, t, rule: !bill.paused_at, stops: bill.stops_from ? fill(t.billPay.stopsFrom, { date: formatDay(bill.stops_from, lang) }) : undefined };
  return (
    <div className="space-y-4">
      <p><PageLink href={`/${lang}/seller/${sellerId}/bills`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{s.navBills}</PageLink></p>
      <BillSummary bill={bill} lang={lang} t={t} heading="h1" />
      <MoreTime bill={bill} lang={lang} t={t} />
      <ShopSaid bill={bill} lang={lang} t={t} />
      {asks && !bill.claim ? <PaymentTerms {...terms}><BillNumber number={bill.number} t={t} /></PaymentTerms> : null}
      {bill.can_claim ? (
        <SayPaid of={{ sellerId, billId: bill.id }} claim={bill.claim ?? null} paid={bill.status === "paid"} left={bill.left_santim ?? 0} stands={bill.stands} first={addisDay(new Date(bill.sent_at ?? bill.created_at))} today={addisDay()} t={sayPaidWords(t)} />
      ) : null}
      {bill.payments?.length ? <section className={`${CARD} p-4`}><BillPayments bill={bill} lang={lang} t={t} /></section> : null}
      <BillLines bill={bill} lang={lang} t={t} />
      {/* While MarkX looks, where to pay stands below: a second payment is what nobody wants. */}
      {asks && bill.claim ? <PaymentTerms {...terms}><BillNumber number={bill.number} t={t} /></PaymentTerms> : null}
    </div>
  );
}
