import type { components } from "@/lib/api/schema";
import { addisDay, formatDate, formatDay, formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { HEADING } from "@/lib/ui";

import { saidWords } from "./BillView";
import { CopyOnce } from "./CopyOnce";
import { Note } from "./Note";

type Bill = components["schemas"]["BillOut"];
type T = Pick<Messages, "billPay">;

/** The bill's number, large, for the note of the payment (D-175). */
export function BillNumber({ number, t }: { number: string; t: T }) {
  const p = t.billPay;
  return (
    <div className="space-y-1 rounded-card border border-highland p-3" data-bill-number="">
      <p className="font-bold">{p.numberTitle}</p>
      <p className="price text-3xl font-extrabold tracking-[0.15em]">{number}</p>
      <p>{p.numberWhy}</p>
      <CopyOnce value={number} label={p.copyNumber} t={p} />
    </div>
  );
}

/** More time that MarkX's staff gave for this bill, until its last day is over, with what they wrote; and,
 * while the bill stops the shop's new orders, what makes them go on (D-189). `rule`: not of a shop that
 * may be closed, whose orders nothing can stop. */
export function MoreTime({ bill, lang, t, rule = true }: { bill: Bill; lang: Locale; t: T; rule?: boolean }) {
  const p = t.billPay;
  if (bill.status !== "sent") return null;
  const given = bill.more_time?.[0];
  const runs = given && !bill.paused_at && given.until >= addisDay();
  return (
    <>
      {runs ? (
        <Note tone="good" as="section" className="space-y-1" data-more-time="">
          <p className="font-bold">{fill(p.moreTime, { date: formatDate(given.until, lang) })}</p>
          <p className="text-sm wrap-anywhere">{fill(p.wrote, { words: given.words })}</p>
          {rule ? <p className="text-sm">{p.moreTimeHolds}</p> : null}
        </Note>
      ) : null}
      {rule && bill.paused_at ? (
        <Note tone="problem" className="space-y-1" data-bill-stops="">
          <p className="font-semibold">{fill(bill.another_stops ? p.stopsWithAnother : p.stops, { date: formatDay(bill.paused_at, lang) })}</p>
          {bill.saying_holds_pause && !bill.another_stops ? <p className="text-sm">{p.stopsSay}</p> : null}
        </Note>
      ) : null}
    </>
  );
}

/** What the shop has said of paying this bill, and what MarkX found, as the shop reads it. `rule`: not
 * of a shop that may be closed, whose orders nothing can pause. */
export function ShopSaid({ bill, lang, t, rule = true }: { bill: Bill; lang: Locale; t: T; rule?: boolean }) {
  const p = t.billPay;
  const last = bill.claims?.at(-1);
  if (bill.claim) {
    return (
      <Note tone="ask" role="status" className="space-y-1" data-bill-said="looking">
        <p className="font-bold">{p.looking}</p>
        <p className="text-sm wrap-anywhere">{saidWords(bill.claim, lang, t)}</p>
        {rule && bill.status === "sent" ? <p className="text-sm">{bill.claim_holds_pause ? p.holds : p.holdsNot}</p> : null}
      </Note>
    );
  }
  // Said until money has come after that answer; of a bill that is paid too, of which something was
  // said to be paid once more.
  if (last?.answer === "nothing" && !bill.payments?.some((one) => one.at > (last.answered_at ?? ""))) {
    return (
      <Note tone="problem" as="section" className="space-y-1" data-bill-said="nothing">
        <h2 className={HEADING}>{p.nothingTitle}</h2>
        <p className="text-sm wrap-anywhere">{fill(p.nothingSaid, { said: saidWords(last, lang, t) })}</p>
        <p className="whitespace-pre-line text-sm wrap-anywhere">{fill(p.wrote, { words: last.answer_words ?? "" })}</p>
        <p className="text-sm font-semibold">{bill.status === "sent" ? p.nothingNow : p.nothingPaid}</p>
        {rule && bill.status === "sent" && !bill.saying_holds_pause ? <p className="text-sm">{p.holdsNot}</p> : null}
      </Note>
    );
  }
  if (last?.answer === "part") {
    // Staff write the payment down with their answer: what came of what was said (D-191).
    const came = bill.payments?.find((one) => one.kind === "paid" && one.at === last.answered_at);
    return <p className="text-sm">{fill(p.partSaid, { amount: `${formatPrice(last.amount_santim, lang)} (${formatDate(last.paid_on, lang)})` })}{came ? ` ${fill(p.partCame, { came: formatPrice(came.amount_santim, lang) })}` : ""}{last.answer_words ? ` ${fill(p.wrote, { words: last.answer_words })}` : ""}</p>;
  }
  return null;
}
