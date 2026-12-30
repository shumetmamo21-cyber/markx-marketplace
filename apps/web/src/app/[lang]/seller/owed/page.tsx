import { notFound, redirect } from "next/navigation";

import { BillNumber, MoreTime, ShopSaid } from "@/components/BillPaid";
import { BillPayments, BillSummary, PaymentTerms } from "@/components/BillView";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { SayPaid } from "@/components/SayPaid";
import { SellerHeader } from "@/components/seller/SellerHeader";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { sayPaidWords } from "@/lib/bill-pay-words";
import { addisDay } from "@/lib/format";
import { isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { getSignedIn } from "@/lib/session";
import { titled } from "@/lib/title";
import { CARD, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/owed">) => titled(params, (t) => t.billPay.owedTitle);

// The bills that somebody's shops still have to pay MarkX, also those of a closed shop, whose own
// pages are gone (D-131, D-175): the number for the payment, "I have paid", and what came of it.
export default async function OwedPage({ params }: PageProps<"/[lang]/seller/owed">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  if (!(await getSignedIn())) redirect(`/${lang}/sign-in?next=/${lang}/seller/owed`);
  const t = await getMessages(lang);
  const owed = found(await (await serverApi()).GET("/api/v1/seller/owed", {}));
  const p = t.billPay;
  const words = sayPaidWords(t);
  return (
    <>
      <SellerHeader lang={lang} name={t.seller.title} t={t} />
      <main id="main" className="mx-auto max-w-xl space-y-4 px-4 py-6 md:py-10">
        <p><PageLink href={`/${lang}/seller`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{t.seller.title}</PageLink></p>
        <h1 className="text-2xl font-extrabold">{p.owedTitle}</h1>
        {owed.bills.length ? <PaymentTerms terms={owed} t={t} rule={false} /> : <p>{p.owedNone}</p>}
        {owed.bills.map((bill) => (
          <section key={bill.id} className={`${CARD} space-y-3 p-4`} data-owed-bill={bill.number}>
            <p className="text-sm font-semibold text-slate wrap-anywhere">{bill.shop_name}</p>
            <BillSummary bill={bill} lang={lang} t={t} heading="h2" />
            <MoreTime bill={bill} lang={lang} t={t} rule={false} />
            <ShopSaid bill={bill} lang={lang} t={t} rule={false} />
            <BillNumber number={bill.number} t={t} />
            {bill.can_claim ? (
              <SayPaid of={{ billId: bill.id }} claim={bill.claim ?? null} paid={false} left={bill.left_santim ?? 0} stands={bill.stands} first={addisDay(new Date(bill.sent_at ?? bill.created_at))} today={addisDay()} t={words} />
            ) : null}
            <BillPayments bill={bill} lang={lang} t={t} />
          </section>
        ))}
      </main>
    </>
  );
}
