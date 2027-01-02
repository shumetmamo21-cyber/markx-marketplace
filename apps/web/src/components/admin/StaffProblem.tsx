import type { components } from "@/lib/api/schema";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { endText, type Item, offerText, type Problem, until } from "@/lib/settling";

import { OfferLines, ProblemFacts, ProblemTalk } from "../ProblemParts";

/** Where a problem stands between shop and buyer, or how it ended, as staff read it (D-176). */
export function StaffProblem({ problem, items, digital, photos, lang, t }: { problem: Problem; items: Item[]; digital: boolean; photos: components["schemas"]["ProblemPhotoOut"][]; lang: Locale; t: Pick<Messages, "units" | "settle" | "decision" | "admin" | "orders" | "labels" | "apiErrors"> }) {
  const s = t.settle;
  const { stage, offer, shop_answer: before } = problem;
  const offered = offer && offer.way !== "none" ? offerText(offer, digital, lang, t) : "";
  const title = !offered ? "" : problem.settled_by ? fill(problem.settled_by === "staff" ? s.decided : t.admin.problemAgreed, { offer: offered }) : fill(s.offerTitle, { offer: offered });
  return (
    <>
      <ProblemFacts problem={problem} items={items} digital={digital} shop lang={lang} t={t} />
      <p className="font-semibold">
        {stage === "done" ? endText(problem, digital, lang, t, { ...t.decision, no_action: t.admin.decisionNoAction, seller_refunded: t.admin.decisionRefunded }) : stage === "staff" ? s[`why_${problem.staff_why ?? "kind"}`] : fill(t.admin[`problemStage_${stage}`], { date: until(problem, lang) })}
      </p>
      {offer && stage !== "done" && (offered || offer.reason) ? <OfferLines title={title} problem={problem} digital={digital} t={t} /> : null}
      {before ? <p className="wrap-anywhere">{fill(t.admin.problemShopAnswer, { answer: before.way === "none" ? s.offerNone : offerText(before, digital, lang, t) })}</p> : null}
      {before?.goods_back ? <p>{s.andGoodsBack}</p> : null}
      {before?.reason ? <p className="whitespace-pre-line wrap-anywhere">{fill(s.shopWrote, { words: before.reason })}</p> : null}
      {problem.decision_reason ? <p className="whitespace-pre-line wrap-anywhere">{problem.decision_reason}</p> : null}
      <ProblemTalk problem={problem} photos={photos} lang={lang} t={t} />
    </>
  );
}
