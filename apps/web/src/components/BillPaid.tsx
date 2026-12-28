import type { components } from "@/lib/api/schema";
import { formatDate, formatPrice } from "@/lib/format";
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

/** What the shop has said of paying this bill, and what MarkX found, as the shop reads it. */
export function ShopSaid({ bill, lang, t }: { bill: Bill; lang: Locale; t: T }) {
  const p = t.billPay;
  const last = bill.claims?.at(-1);
  if (bill.claim) {
    return (
      <Note tone="ask" role="status" className="space-y-1" data-bill-said="looking">
        <p className="font-bold">{p.looking}</p>
        <p className="text-sm wrap-anywhere">{saidWords(bill.claim, lang, t)}</p>
        {bill.status === "sent" ? <p className="text-sm">{bill.claim_holds_pause ? p.holds : p.holdsNot}</p> : null}
      </Note>
    );
  }
  if (last?.answer === "nothing" && bill.status === "sent") {
    return (
      <Note tone="problem" as="section" className="space-y-1" data-bill-said="nothing">
        <h2 className={HEADING}>{p.nothingTitle}</h2>
        <p className="text-sm wrap-anywhere">{fill(p.nothingSaid, { said: saidWords(last, lang, t) })}</p>
        <p className="whitespace-pre-line text-sm wrap-anywhere">{fill(p.wrote, { words: last.answer_words ?? "" })}</p>
        <p className="text-sm font-semibold">{p.nothingNow}</p>
      </Note>
    );
  }
  if (last?.answer === "part") {
    return <p className="text-sm">{fill(p.partSaid, { amount: `${formatPrice(last.amount_santim, lang)} (${formatDate(last.paid_on, lang)})` })}{last.answer_words ? ` ${fill(p.wrote, { words: last.answer_words })}` : ""}</p>;
  }
  return null;
}
