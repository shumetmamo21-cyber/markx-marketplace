import { notFound } from "next/navigation";

import { BillLines, BillSummary, PaymentTerms } from "@/components/BillView";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { shopTitled } from "@/lib/title";
import { LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/bills/[billId]">) => shopTitled(params, (t) => t.seller.billsTitle);

// One monthly bill, line by line (D-116): each completed sale's fee, any fee
// taken back, any credit carried from an earlier bill, and how to pay.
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
  return (
    <div className="space-y-4">
      <p><PageLink href={`/${lang}/seller/${sellerId}/bills`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{s.navBills}</PageLink></p>
      <BillSummary bill={bill} lang={lang} t={t} heading="h1" />
      <BillLines bill={bill} lang={lang} t={t} />
      {bill.status === "sent" && bill.total_santim > 0 ? <PaymentTerms terms={data} t={t} /> : null}
    </div>
  );
}
