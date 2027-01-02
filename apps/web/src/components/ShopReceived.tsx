import type { components } from "@/lib/api/schema";
import { fill, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";

import { Note } from "./Note";
import type { Whose } from "./ReceivedForms";
import { TalkForm } from "./TalkForm";

// The messages with MarkX staff about an order (D-134), for all who read them, and what a shop reads when its
// buyer says that the order came. Without the buyer's own two buttons, which no shop uses (D-214).

type Received = components["schemas"]["ReceivedOut"];
type Talk = components["schemas"]["ConversationOut"];
export type T = Pick<Messages, "received" | "labels" | "apiErrors">;
export type Asked = { received?: Received | null; conversation?: Talk | null };

/** What was written, and the field for an answer once staff have asked. */
export function TalkPart({ talk, whose, t, alone = false }: { talk: Talk | null | undefined; whose: Whose; t: T; alone?: boolean }) {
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
