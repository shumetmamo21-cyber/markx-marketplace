import type { components } from "@/lib/api/schema";
import { sayPaidWords } from "@/lib/bill-pay-words";
import { addisDay, formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { CARD } from "@/lib/ui";

import { BillNumber, ShopSaid } from "./BillPaid";
import { BillPayments, BillSummary, PaymentTerms } from "./BillView";
import { SayPaid } from "./SayPaid";

type Owed = components["schemas"]["OwedBillsOut"];

/** The bills somebody's shops still have to pay MarkX, a closed shop's too, and
 * how to pay (D-131). Each names its shop: this person may have had several. Whoever opened the shop says
 * here that they have paid (D-175), also when it is closed and has no pages any more. */
export function OwedBills({ owed, lang, t }: { owed: Owed; lang: Locale; t: Messages }) {
  const words = sayPaidWords(t);
  return (
    <div className="space-y-4" data-owed-bills="">
      <ul className="space-y-3">
        {owed.bills.map((bill) => (
          <li key={bill.id} className={`${CARD} space-y-3 p-4`}>
            <p className="text-sm font-semibold text-slate wrap-anywhere">{bill.shop_name}</p>
            <BillSummary bill={bill} lang={lang} t={t} />
            <BillPayments bill={bill} lang={lang} t={t} />
            {bill.claim ? null : <BillNumber number={bill.number} t={t} />}
            <ShopSaid bill={bill} lang={lang} t={t} />
            {bill.can_claim ? (
              <SayPaid of={{ billId: bill.id }} claim={bill.claim ?? null} paid={false} left={bill.left_santim ?? 0} first={addisDay(new Date(bill.sent_at ?? bill.created_at))} today={addisDay()} t={words} />
            ) : null}
          </li>
        ))}
      </ul>
      {owed.credit_santim > 0 ? <p className="font-semibold">{fill(t.seller.owesCredit, { amount: formatPrice(owed.credit_santim, lang) })}</p> : null}
      <PaymentTerms terms={owed} t={t} rule={false} />
    </div>
  );
}
