import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";

import { DecideReceivedForm, WriteToBothForm } from "./ReceivedForms";
import { EndReported, LookAtReport } from "./ReportForms";

type Part = Pick<components["schemas"]["BuyerSellerOrderOut"], "id" | "status" | "received" | "conversation" | "digital_payment">;

// The orders desk on an order that the shop says did not arrive (D-134): what
// each side says, the messages between the three, and the decision. `decides`:
// this role handles cases; the others only read. `guest`: this
// buyer gets no message, so staff have to call.
export function StaffReceived({ part, guest, decides, lang, t }: { part: Part; guest: boolean; decides: boolean; lang: Locale; t: Messages }) {
  const { received: asked, conversation: talk } = part;
  if (!asked && !talk) return null;
  // A digital order that was said to be paid, whose buyer asked for help (D-135).
  const reported = part.status === "confirmed" && Boolean(part.digital_payment?.problem_reported_at);
  const a = t.admin;
  const text = { admin: a, apiErrors: t.apiErrors };
  const at = (time: string | null | undefined) => (time ? formatDateTime(time, lang) : "");
  return (
    <div className={`space-y-3 rounded-card border p-3 text-sm ${asked?.waits_for_staff || reported ? "border-clay" : "border-line"}`} data-staff-received="">
      {asked ? (
        <>
          {asked.answer === "yes" ? <h3 className="text-base font-bold">{a.afterAllTitle}</h3> : null}
          <p>{fill(asked.by_rider ? a.afterAllShop_failed_rider : a[`afterAllShop_${asked.cause}`], { date: at(asked.asked_at) })}</p>
          <p className="font-semibold">
            {asked.answer
              ? fill(asked.answer === "yes" ? a.afterAllBuyer : a.afterAllBuyerNo, { date: at(asked.answered_at) })
              : asked.can_answer ? fill(a.afterAllAsked, { date: at(asked.answer_until) }) : a.afterAllNoAnswer}
          </p>
          {asked.decision ? (
            <p className="font-semibold wrap-anywhere">{asked.decision === "delivered" ? t.received.decidedYes : t.received.decidedNo} {fill(t.received.reason, { reason: asked.decision_reason ?? "" })}</p>
          ) : null}
        </>
      ) : null}
      {talk?.messages.length ? (
        <ul className="space-y-1">
          {talk.messages.map((message, index) => (
            <li key={index} className="whitespace-pre-line wrap-anywhere"><span className="font-semibold">{codeLabel(t, "author", message.author_type)}:</span> {message.body} <span className="text-slate">({at(message.created_at)})</span></li>
          ))}
        </ul>
      ) : null}
      {decides && talk?.open ? (
        <div className={`space-y-2 ${asked || talk.messages.length ? "border-t border-line pt-3" : ""}`}>
          <h4 className="font-bold">{a.askBoth}</h4>
          <p className="text-slate">{guest ? a.askBothNoteGuest : a.askBothNote}</p>
          <WriteToBothForm partId={part.id} t={text} />
        </div>
      ) : null}
      {decides && asked?.waits_for_staff ? (
        <div className="space-y-2 border-t border-line pt-3"><DecideReceivedForm partId={part.id} t={text} /></div>
      ) : null}
      {decides && reported ? (
        <>
          <div className="space-y-2 border-t border-line pt-3">
            {part.digital_payment?.looked_at ? <p>{fill(a.reportLooked, { date: at(part.digital_payment.looked_at) })}</p> : null}
            <p className="text-slate">{a.reportLookNote}</p>
            <LookAtReport partId={part.id} t={text} />
          </div>
          <div className="space-y-2 border-t border-line pt-3">
            <h4 className="font-bold">{a.reportEnd}</h4>
            <p>{a.reportEndNote}</p>
            <EndReported partId={part.id} t={text} />
          </div>
        </>
      ) : null}
    </div>
  );
}
