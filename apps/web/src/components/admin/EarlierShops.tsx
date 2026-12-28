import { PageLink } from "@/components/PageLink";
import type { components } from "@/lib/api/schema";
import { formatMonth } from "@/lib/bills";
import { formatDay, formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { CARD, HEADING, LINK } from "@/lib/ui";

type Shop = components["schemas"]["EarlierShopOut"];

/** The other shops of the person who applies and of the application's TIN,
 * for the staff who decide it (D-131): how each ended, what it still owes. */
export function EarlierShops({ shops, lang, t }: { shops: Shop[]; lang: Locale; t: Messages }) {
  const a = t.admin;
  return (
    <section aria-labelledby="earlier-shops" className={`${CARD} space-y-3 p-4`} data-earlier-shops={shops.length}>
      <h2 id="earlier-shops" className={HEADING}>{a.earlierTitle}</h2>
      {shops.length === 0 ? <p className="text-sm">{a.earlierNone}</p> : (
        <>
          <p className="text-sm text-slate">{a.earlierLead}</p>
          <ul className="divide-y divide-line">
            {shops.map((shop) => {
              const ended = shop.ended_at ? formatDay(shop.ended_at, lang) : "";
              return (
                <li key={shop.seller_id} className="space-y-1 py-3 text-sm">
                  <PageLink href={`/${lang}/admin/sellers/${shop.seller_id}`} className={LINK}>{shop.trade_name}</PageLink>
                  <p>{shop.same_person && shop.same_tin ? a.earlierSameBoth : shop.same_person ? a.earlierSamePerson : a.earlierSameTin}</p>
                  <p>
                    {shop.review_state === "rejected" ? fill(a.earlierRefused, { date: ended, reason: shop.reason ?? "" }) : shop.status === "closed" ? (ended ? fill(a.earlierClosed, { date: ended }) : a.earlierClosedOnce) : fill(a.earlierOpen, { status: codeLabel(t, "sellerStatus", shop.status) })}
                  </p>
                  {shop.had_free_months ? <p>{a.earlierFree}</p> : null}
                  {shop.bills.length === 0 ? <p>{a.earlierNoBills}</p> : (
                    <ul className="space-y-1">
                      {shop.bills.map((bill) => (
                        <li key={bill.id} className="font-semibold text-clay">
                          {fill(bill.status === "draft" ? a.earlierBillDraft : a.earlierBillUnpaid, { month: formatMonth(bill.month, lang), amount: formatPrice(bill.left_santim ?? bill.total_santim, lang) })}
                          {bill.said_paid ? ` ${a.earlierBillSaid}` : ""}
                        </li>
                      ))}
                    </ul>
                  )}
                  {shop.credit_santim > 0 ? <p className="font-semibold">{fill(a.earlierCredit, { amount: formatPrice(shop.credit_santim, lang) })}</p> : null}
                  {shop.not_billed_santim > 0 ? <p className="font-semibold">{fill(a.earlierNotBilled, { amount: formatPrice(shop.not_billed_santim, lang) })}</p> : null}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}
