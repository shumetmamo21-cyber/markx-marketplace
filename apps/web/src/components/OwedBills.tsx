import type { components } from "@/lib/api/schema";
import { formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON, CARD } from "@/lib/ui";

import { MoreTime } from "./BillPaid";
import { BillSummary, PaymentTerms } from "./BillView";
import { PageLink } from "./PageLink";

type Owed = components["schemas"]["OwedBillsOut"];

/** The bills somebody's shops still have to pay MarkX, a closed shop's too, and
 * how to pay (D-131). Each names its shop: this person may have had several. The page behind the
 * button has the number for the payment and "I have paid" (D-175): the frame of the Seller centre
 * shows these bills of a closed shop, and would carry that form onto every page of every shop. */
export function OwedBills({ owed, lang, t }: { owed: Owed; lang: Locale; t: Pick<Messages, "seller" | "billPay"> }) {
  return (
    <div className="space-y-4" data-owed-bills="">
      <ul className="space-y-3">
        {owed.bills.map((bill) => (
          <li key={bill.id} className={`${CARD} space-y-1 p-4`}>
            <p className="text-sm font-semibold text-slate wrap-anywhere">{bill.shop_name}</p>
            <BillSummary bill={bill} lang={lang} t={t} />
            <MoreTime bill={bill} lang={lang} t={t} rule={false} />
          </li>
        ))}
      </ul>
      <p><PageLink href={`/${lang}/seller/owed`} className={BUTTON}>{t.billPay.openOwed}</PageLink></p>
      {owed.credit_santim > 0 ? <p className="font-semibold">{fill(t.seller.owesCredit, { amount: formatPrice(owed.credit_santim, lang) })}</p> : null}
      <PaymentTerms terms={owed} t={t} rule={false} />
    </div>
  );
}
