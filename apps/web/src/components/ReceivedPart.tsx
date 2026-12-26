import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";

import { Note } from "./Note";
import { Notices } from "./Notices";
import { ReceivedAnswer, TalkForm, type Whose } from "./ReceivedForms";

// "Did you get this order?" and the messages with MarkX staff about it (D-134),
// on the buyer's order page, on a guest's own link and on the shop's page.

type Received = components["schemas"]["ReceivedOut"];
type Talk = components["schemas"]["ConversationOut"];
type T = Pick<Messages, "received" | "labels" | "apiErrors">;
type Asked = { received?: Received | null; conversation?: Talk | null };

/** What was written, and the field for an answer once staff have asked. */
function TalkPart({ talk, whose, t, alone = false }: { talk: Talk | null | undefined; whose: Whose; t: T; alone?: boolean }) {
  const w = t.received;
  if (!talk?.messages.length) return null;
  return (
    <div className={`space-y-2 ${alone ? "" : "border-t border-line pt-3"}`}>
      <h3 className="font-semibold">{w.talkTitle}</h3>
      <p className="text-slate">{w.talkAll}</p>
      <ul className="space-y-1">
        {talk.messages.map((message, index) => (
          <li key={index} className="whitespace-pre-line wrap-anywhere"><span className="font-semibold">{codeLabel(t, "author", message.author_type)}:</span> {message.body}</li>
        ))}
      </ul>
      {talk.open ? <TalkForm whose={whose} words={{ label: w.talkLabel, send: w.talkSend, sent: w.talkSent, closed: w.talkClosed }} t={{ apiErrors: t.apiErrors }} /> : null}
    </div>
  );
}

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

/** For the shop: only what concerns it. Whether the buyer was asked, or said
 * that they did not get it, is no news to a shop that says the same. */
export function ShopReceived({ part, whose, t }: { part: Asked; whose: Whose; t: T }) {
  const w = t.received;
  const { received: asked, conversation: talk } = part;
  if (asked?.answer !== "yes") {
    // A digital order whose buyer asked MarkX for help (D-135).
    return talk?.messages.length ? <Note as="section" tone={talk.open ? "ask" : "plain"} className="space-y-2 text-sm" data-shop-talk=""><TalkPart alone talk={talk} whose={whose} t={t} /></Note> : null;
  }
  return (
    <Note as="section" tone={asked.waits_for_staff ? "problem" : "plain"} className="space-y-2 text-sm" data-shop-received="">
      <h2 className="text-base font-bold">{w.shopTitle}</h2>
      <p>{asked.by_rider ? w.shopSaid_failed_rider : w[`shopSaid_${asked.cause}`]}</p>
      {asked.waits_for_staff ? <p>{w.shopWaits}</p> : null}
      {asked.decision ? (
        <>
          <p className="font-semibold">{asked.decision === "delivered" ? w.decidedYes : w.decidedNo}</p>
          <p className="whitespace-pre-line wrap-anywhere">{fill(w.reason, { reason: asked.decision_reason ?? "" })}</p>
          <p>{asked.decision === "delivered" ? w.shopCharged : w.shopNotCharged}</p>
        </>
      ) : null}
      <TalkPart talk={talk} whose={whose} t={t} />
    </Note>
  );
}
