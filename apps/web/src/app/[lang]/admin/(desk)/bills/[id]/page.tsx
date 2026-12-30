import { notFound } from "next/navigation";

import { BillAnswerForms, MoreTimeForm, WriteDownPayment } from "@/components/admin/BillForms";
import { SendBillForm } from "@/components/admin/StaffActions";
import { BillLines, BillPayments, BillSummary, saidWords } from "@/components/BillView";
import { FoldTitle } from "@/components/Fold";
import { Icon } from "@/components/Icon";
import { Note } from "@/components/Note";
import { Notices } from "@/components/Notices";
import { PageLink } from "@/components/PageLink";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { santimAsTyped } from "@/lib/amounts";
import { addisDay, formatDate, formatDay, formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { BUTTON, CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/bills/[id]">) => staffTitled(params, (t) => t.admin.navBills);

// One shop's bill (D-116): a draft is checked and sent, once it is written where shops pay MarkX. When
// the shop says that it has paid, staff look and answer with one press; a payment that it did not
// announce is written down (D-175). What came lifts any pause on the shop's new orders.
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
  // What the shop paid too much before (D-175).
  const comesOff = bill.comes_off_santim ?? 0;
  return (
    <div className="max-w-3xl space-y-4">
      <p><PageLink href={`/${lang}/admin/bills`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{a.navBills}</PageLink></p>
      <p className="text-lg font-bold wrap-anywhere">{bill.shop_name}</p>
      <BillSummary bill={bill} lang={lang} t={t} heading="h1" />
      {bill.reminded_at ? <p className="text-sm">{fill(a.billReminded, { date: formatDay(bill.reminded_at, lang) })}</p> : null}
      {bill.paused_at && bill.status === "sent" ? <p role="status" className="font-semibold text-clay">{fill(a.billPausedShop, { date: formatDay(bill.paused_at, lang) })}</p> : null}
      {/* What an answer has led to is said here: its form is gone with it. */}
      <Notices>
        {bill.claim ? (
          <Note as="section" tone="ask" className="space-y-3" data-bill-claim="">
            <h2 className={HEADING}>{a.billClaimTitle}</h2>
            <p className="font-semibold wrap-anywhere">{saidWords(bill.claim, lang, t)}</p>
            <p className="text-sm">{a.billClaimLook}</p>
            {bill.status === "sent" && !bill.claim_holds_pause ? <p className="text-sm font-semibold text-clay">{a.billClaimSame}</p> : null}
            {bill.reference_counted?.length ? (
              <div role="alert" className="space-y-1 text-sm font-semibold text-clay" data-reference-counted="">
                <p>{a.billReferenceCounted}</p>
                <ul className="list-disc pl-5">
                  {bill.reference_counted.map((one, index) => (
                    <li key={index} className="wrap-anywhere">{fill(a.billReferenceWhere, { shop: one.shop_name, number: one.number, amount: formatPrice(one.amount_santim, lang), date: formatDay(one.at, lang) })}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <BillAnswerForms key={bill.claim.id} billId={bill.id} claimId={bill.claim.id} all={fill(a.billAll, { amount: formatPrice(bill.claim.amount_santim, lang) })} t={text} />
          </Note>
        ) : null}
        {bill.payments?.length || bill.claims?.length || bill.more_time?.length ? (
          <section className={`${CARD} space-y-3 p-4`}>
            <BillPayments bill={bill} lang={lang} t={t} />
            {bill.claims?.length ? (
              <div className="space-y-1 text-sm">
                <h3 className="font-semibold">{a.billSaidBefore}</h3>
                <ul className="space-y-2">
                  {bill.claims.map((claim) => (
                    <li key={claim.id} className="wrap-anywhere">
                      {saidWords(claim, lang, t)}
                      <span className="block text-slate">{claim.answer ? fill(a[`billFound_${claim.answer}`], { words: claim.answer_words ?? "" }) : null}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {bill.more_time?.length ? (
              <div className="space-y-1 text-sm" data-more-time="">
                <h3 className="font-semibold">{a.billMoreTimeBefore}</h3>
                <ul className="space-y-2">
                  {bill.more_time.map((one) => (
                    <li key={one.at} className="wrap-anywhere">{fill(a.billMoreTimeLine, { until: formatDate(one.until, lang), at: formatDay(one.at, lang), words: one.words })}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </section>
        ) : null}
        {bill.more_time_first && bill.more_time_last ? (
          <details className={`${CARD} p-4`} data-give-time="">
            <FoldTitle>{a.billMoreTime}</FoldTitle>
            <div className="space-y-3 pt-2">
              <p className="text-sm">{a.billMoreTimeLead}</p>
              <MoreTimeForm key={bill.more_time_first} billId={bill.id} first={bill.more_time_first} last={bill.more_time_last} between={fill(a.billMoreTimeDayHint, { first: formatDate(bill.more_time_first, lang), last: formatDate(bill.more_time_last, lang) })} t={text} />
            </div>
          </details>
        ) : null}
        {bill.status === "draft" ? (
          <section className={`${CARD} space-y-3 p-4`}>
            {comesOff ? <p className="text-sm font-semibold">{fill(a.billComesOff, { amount: formatPrice(comesOff, lang) })}</p> : null}
            {bill.total_santim > comesOff && !data.payment_details ? (
              <>
                <p className="font-semibold text-clay">{a.billNowhere}</p>
                {me.staff.capabilities.includes("manage_staff_and_settings")
                  ? <p><PageLink href={`/${lang}/admin/settings#billing.markx_payment_details`} className={BUTTON}>{a.billNowhereLink}</PageLink></p>
                  : <p>{a.billNowhereAsk}</p>}
              </>
            ) : <SendBillForm billId={bill.id} dueDays={data.due_days} t={text} />}
          </section>
        ) : null}
        <BillLines bill={bill} lang={lang} t={t} />
        {bill.status !== "draft" && bill.total_santim > 0 && !bill.claim ? (
          <details className={`${CARD} p-4`} open={bill.status === "sent"}>
            <FoldTitle>{bill.status === "paid" ? a.billOnceMore : a.billMarkPaid}</FoldTitle>
            <div className="pt-2">
              <WriteDownPayment key={bill.received_santim} billId={bill.id} left={bill.left_santim ? santimAsTyped(bill.left_santim) : ""} seen={bill.received_santim ?? 0} onceMore={bill.status === "paid"} today={addisDay()} t={text}>
                {bill.status === "paid" ? <p className="text-sm">{a.billOnceMoreLead}</p> : null}
              </WriteDownPayment>
            </div>
          </details>
        ) : null}
      </Notices>
    </div>
  );
}
