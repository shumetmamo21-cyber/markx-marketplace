import { formatDateTime } from "@/lib/format";
import { fill, type Locale } from "@/lib/i18n";

import { Note } from "./Note";
import { Notices } from "./Notices";
import { ReceivedAnswer, type Whose } from "./ReceivedForms";
import { type Asked, type T, TalkPart } from "./ShopReceived";

export { ShopReceived } from "./ShopReceived";

// "Did you get this order?" and the messages with MarkX staff about it (D-134),
// on the buyer's order page, on a guest's own link and on the shop's page.

/** For the buyer, signed in or on a guest's link. */
export function ReceivedPart({ part, whose, lang, t }: { part: Asked; whose: Whose; lang: Locale; t: T }) {
  const w = t.received;
  const { received: asked, conversation: talk } = part;
  // What an answer leads to stands where the buttons were.
  return (
    <Notices>
      {asked && (asked.can_answer || asked.answer) ? (
        <Note as="section" tone={asked.can_answer && !asked.answer ? "ask" : "plain"} className="space-y-3 text-sm" data-received="">
          <h3 className="text-base font-bold">{w.title}</h3>
          <p>{asked.by_rider ? w.why_failed_rider : w[`why_${asked.cause}`]}</p>
          {asked.answer ? <p className="font-semibold">{asked.answer === "yes" ? w.saidYes : w.saidNo}</p> : null}
          {asked.waits_for_staff ? <p>{w.staffLook}</p> : null}
          {asked.decision ? (
            <>
              <p className="font-semibold">{asked.decision === "delivered" ? w.decidedYes : w.decidedNo}</p>
              <p className="whitespace-pre-line wrap-anywhere">{fill(w.reason, { reason: asked.decision_reason ?? "" })}</p>
            </>
          ) : null}
          {asked.can_answer ? (
            <ReceivedAnswer
              whose={whose}
              answer={asked.answer}
              words={{ yes: w.yes, no: w.no, change: w.change, thanks: w.thanks, closed: w.closed, until: fill(w.until, { date: formatDateTime(asked.answer_until, lang) }) }}
              t={{ apiErrors: t.apiErrors }}
            />
          ) : null}
          <TalkPart talk={talk} whose={whose} t={t} />
        </Note>
      ) : talk?.messages.length ? (
        <Note as="section" tone={talk.open ? "ask" : "plain"} className="space-y-2 text-sm" data-buyer-talk=""><TalkPart alone talk={talk} whose={whose} t={t} /></Note>
      ) : null}
    </Notices>
  );
}
