import type { ReactNode } from "react";

import type { components } from "@/lib/api/schema";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { endText, type Item, offerText, type Problem, reasonBy, until, wishText, wouldFit, wrongGoods } from "@/lib/settling";

import { NotLoaded } from "./NotLoaded";
import { Note } from "./Note";
import { PhotoUpload } from "./PhotoUpload";
import { ProblemMessageForm } from "./ProblemMessageForm";
import { ProblemPhotos } from "./ProblemPhotos";
import { ProblemSteps } from "./ProblemSteps";
import type { Whose } from "./ReceivedForms";

type Photo = components["schemas"]["ProblemPhotoOut"];
type T = Pick<Messages, "orders" | "decision" | "problemType" | "labels" | "settle" | "apiErrors">;

/** What was reported: the kind, which goods, and what the buyer would like. For every side. */
export function ProblemFacts({ problem, items, digital, shop = false, lang, t }: { problem: Problem; items: Item[]; digital: boolean; shop?: boolean; lang: Locale; t: Pick<Messages, "settle"> }) {
  const s = t.settle;
  const goods = wrongGoods(problem, items, lang);
  return (
    <>
      {goods && items.length + (items[0]?.quantity ?? 0) > 2 ? <p className="wrap-anywhere">{fill(s.wrongGoods, { goods })}</p> : null}
      {problem.wish === "unknown" ? null : <p>{fill(shop ? s.buyerWishes : s.wished, { wish: wishText(problem.wish, digital, t) })}</p>}
      {wouldFit(problem, lang) ? <p className="font-semibold">{fill(s.wouldFit, { which: wouldFit(problem, lang) })}</p> : null}
    </>
  );
}

/** What each side wrote, and the photos. `photos` undefined: they could not be read. */
export function ProblemTalk({ problem, photos, lang, t }: { problem: Problem; photos: Photo[] | undefined; lang: Locale; t: Pick<Messages, "orders" | "labels" | "apiErrors"> }) {
  return (
    <>
      {problem.messages.length ? (
        <div className="space-y-1">
          <h3 className="font-semibold">{t.orders.problemMessages}</h3>
          <ul className="space-y-1">
            {problem.messages.map((message, index) => (
              <li key={index} className="break-words"><span className="font-semibold">{codeLabel(t, "author", message.author_type)}:</span> {message.body}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {!photos ? <NotLoaded t={t} /> : photos.length ? (
        <div className="space-y-1">
          <h3 className="font-semibold">{t.orders.problemPhotos}</h3>
          <ProblemPhotos photos={photos} lang={lang} t={t} />
        </div>
      ) : null}
    </>
  );
}

/** What the shop offers or staff decided, with the reason, and whether the goods go back. `shop`: the
 * shop itself reads it. */
export function OfferLines({ title, problem, digital, shop = false, t }: { title: string; problem: Problem; digital: boolean; shop?: boolean; t: Pick<Messages, "settle"> }) {
  const { offer } = problem;
  if (!offer) return null;
  return (
    <>
      {title ? <p className="text-base font-bold wrap-anywhere">{title}</p> : null}
      {offer.way === "all_back" && !digital ? <p>{offer.goods_back ? t.settle.andGoodsBack : t.settle.andKeep}</p> : null}
      {offer.reason ? <p className="whitespace-pre-line wrap-anywhere">{fill(reasonBy(problem) === "staff" ? t.settle.staffWrote : shop ? t.settle.youWrote : t.settle.shopWrote, { words: offer.reason })}</p> : null}
    </>
  );
}

// A problem with goods that came, as its buyer reads it (D-176), on their own page and, for a guest, on
// the page behind the order's link: how it stands and who acts until when comes first, then what they
// can say to it; what was written and the photos below.
export function ProblemCard({ whose, part, digital, photos, photoPath, lang, t }: { whose: Exclude<Whose, { sellerId: string }>; part: { problem: Problem | null; items: Item[] }; digital: boolean; photos: Photo[] | undefined; photoPath: string; lang: Locale; t: T }) {
  const { problem } = part;
  if (!problem) return null;
  const s = t.settle;
  const { stage, offer } = problem;
  const date = until(problem, lang);
  const offered = offer && offer.way !== "none" ? offerText(offer, digital, lang, t, problem.instead) : "";
  const steps = { yes: s.yes, no: s.no, noWords: s.noWords, noSend: s.noSend, back: s.back, itIsThere: s.itIsThere, notYet: s.notYet, thereAlready: s.thereAlready, saidYes: s.saidYes, saidNo: s.saidNo, ended: s.ended, saidNotYet: s.saidNotYet, moved: s.moved };
  const act = (kind: "offer" | "doing" | "check" | "late") => <ProblemSteps whose={whose} kind={kind} offer={offer?.number ?? 0} words={steps} t={{ apiErrors: t.apiErrors }} />;
  const now: ReactNode =
    stage === "shop" ? <p>{fill(s.waitsForShop, { date })}</p>
      : stage === "buyer" ? (
        <>
          <OfferLines title={fill(s.offerTitle, { offer: offered })} problem={problem} digital={digital} t={t} />
          <p>{fill(s.offerAsk, { date })}</p>
          {act("offer")}
        </>
      ) : stage === "doing" ? (
        <>
          <OfferLines title={fill(problem.settled_by === "staff" ? s.decided : s.agreed, { offer: offered })} problem={problem} digital={digital} t={t} />
          <p>{fill(s.shopDoes, { date })}</p>
          {act("doing")}
        </>
      ) : stage === "check" ? (
        <>
          <OfferLines title={fill(problem.settled_by === "staff" ? s.decided : s.agreed, { offer: offered })} problem={problem} digital={digital} t={t} />
          <p className="font-semibold">{s.isItThere}</p>
          {act("check")}
          <p className="text-slate">{fill(s.silence, { date })}</p>
        </>
      ) : stage === "staff" ? (
        <>
          <p className="font-semibold">{s[`why_${problem.staff_why ?? "kind"}`]}</p>
          {offer && (offer.reason || offered) ? <OfferLines title={offered ? fill(problem.settled_by === "staff" ? s.decided : problem.settled_by ? s.agreed : s.offerTitle, { offer: offered }) : ""} problem={problem} digital={digital} t={t} /> : null}
          <p>{fill(s.withStaff, { date })}</p>
          {problem.settled_by ? act("late") : null}
        </>
      ) : (
        <>
          <p className="font-semibold">{endText(problem, digital, lang, t, t.decision)}</p>
          {problem.decision_reason && problem.settled_by !== "both" ? <p className="whitespace-pre-line wrap-anywhere">{fill(s.staffWrote, { words: problem.decision_reason })}</p> : null}
          {problem.done_by === "time" ? <p className="text-slate">{s.byTime}</p> : null}
        </>
      );
  const open = stage !== "done";
  return (
    <Note tone={stage === "buyer" || stage === "check" ? "ask" : open ? "problem" : "plain"} className="space-y-3 text-sm" data-problem={stage}>
      <p className="font-semibold">{fill(t.orders.problemOpen, { type: t.problemType[problem.problem_type as keyof typeof t.problemType] ?? problem.problem_type })}</p>
      {now}
      {open && offer?.way !== "another_piece" ? <p className="text-slate">{s.money}</p> : null}
      <div className="space-y-2 border-t border-line pt-3">
        <p className="whitespace-pre-line break-words">{problem.description}</p>
        <ProblemFacts problem={problem} items={part.items} digital={digital} lang={lang} t={t} />
        <ProblemTalk problem={problem} photos={photos} lang={lang} t={t} />
      </div>
      {open ? (
        <div className="space-y-3 border-t border-line pt-3">
          <ProblemMessageForm from={whose} words={{ label: t.orders.problemMessage, send: t.orders.problemMessageSend, sent: t.orders.messageSent, decided: t.orders.problemDecided }} t={{ apiErrors: t.apiErrors }} />
          <p className="text-slate">{t.orders.problemPhotoHint}</p>
          <PhotoUpload path={photoPath} label={t.orders.problemPhotoAdd} send={t.orders.problemPhotoSend} sent={t.orders.problemPhotoSent} decided={t.orders.problemDecided} t={{ apiErrors: t.apiErrors }} />
        </div>
      ) : null}
    </Note>
  );
}
