import type { ReactNode } from "react";

import type { components } from "@/lib/api/schema";
import { formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { endText, offerText, shopProblemWords, until } from "@/lib/settling";
import { HEADING, LINK } from "@/lib/ui";
import { unitWords } from "@/lib/units";
import { sizedGoods } from "@/lib/which-size";

import { Note } from "../Note";
import { PageLink } from "../PageLink";
import { OfferLines, ProblemFacts, ProblemTalk } from "../ProblemParts";
import { GoodsBack, PhotoUpload, ProblemMessageForm, ShopAnswer, ShopDone } from "./OrderLate";

type Order = components["schemas"]["SellerOrderOut"];
type Photo = components["schemas"]["ProblemPhotoOut"];

// A problem that a buyer reported, as the shop reads it (S-16, D-176): what is wrong and what the buyer
// would like; then what the shop has to do now, and until when; then what was written, and the photos.
export function ShopProblemCard({ order, sellerId, photos, lang, t }: { order: Order; sellerId: string; photos: Photo[] | undefined; lang: Locale; t: Messages }) {
  const { problem } = order;
  if (!problem) return null;
  const s = t.settle;
  const { stage, offer } = problem;
  const digital = order.delivery_method === "digital";
  const of = { sellerId, partId: order.id };
  const forms = { of, words: shopProblemWords(t), t: { apiErrors: t.apiErrors } };
  const items = order.items.map(({ id, title, variant_label, quantity, unit, digital_delivery }) => ({ id, title, variant_label, quantity, unit, digital_delivery }));
  const date = until(problem, lang);
  const offered = offer && offer.way !== "none" ? offerText(offer, digital, lang, t, problem.instead) : "";
  const wrong = new Set(problem.goods.map((one) => one.order_item_id));
  const piece = offer?.way === "another_piece";
  const keys = piece ? items.filter((item) => item.digital_delivery === "key" && wrong.has(item.id)) : [];
  const files = piece && items.some((item) => item.digital_delivery && item.digital_delivery !== "key" && wrong.has(item.id));
  // Of a product in several sizes another one may take its place (D-209).
  const goods = sizedGoods(problem, order.items);
  const answer = (before: typeof offer) => <ShopAnswer {...forms} goods={goods} before={before} pieceLeft={problem.piece_left ?? false} digital={digital} all={fill(s.offerAll, { amount: formatPrice(order.total_santim, lang) })} below={order.items_total_santim} />;
  const settled = <OfferLines title={fill(problem.settled_by === "staff" ? s.decided : s.agreedShop, { offer: offered })} problem={problem} digital={digital} shop t={t} />;
  const toDo = (
    <>
      <p>{piece ? null : `${s.payDirectly} `}{fill(s.doUntil, { date })}</p>
      {files ? <p>{s.fileFirst} <PageLink href={`/${lang}/seller/${sellerId}/listings`} className={LINK}>{s.fileLink}</PageLink></p> : null}
      <ShopDone {...forms} piece={piece} keys={keys} />
    </>
  );
  const now: ReactNode =
    stage === "shop" ? (
      <>
        <h3 className="text-base font-bold">{s.shopTitle}</h3>
        <p className="font-semibold">{fill(s.shopUntil, { date })}</p>
        {answer(null)}
      </>
    ) : stage === "buyer" ? (
      <>
        <OfferLines title={fill(s.youOffered, { offer: offered })} problem={problem} digital={digital} shop t={t} />
        <p>{fill(s.buyerDecides, { date })}</p>
        {answer(offer)}
      </>
    ) : stage === "doing" ? <>{settled}{toDo}</>
      : stage === "check" ? <>{settled}<p>{fill(s.waitsForBuyer, { date })}</p></>
        : stage === "staff" ? (
          <>
            <p className="font-semibold">{s[`why_${problem.staff_why ?? "kind"}`]}</p>
            {problem.settled_by ? settled : offer ? <OfferLines title={offered ? fill(s.youOffered, { offer: offered }) : ""} problem={problem} digital={digital} shop t={t} /> : null}
            {problem.staff_why === "not_done" ? <ShopDone {...forms} piece={piece} keys={keys} /> : null}
            <p>{fill(s.withStaff, { date })}</p>
          </>
        ) : (
          <>
            <p className="font-semibold">{endText(problem, digital, lang, t, { ...t.decision, seller_refunded: t.seller.decisionRefunded })}</p>
            {problem.decision_reason && problem.settled_by !== "both" ? <p className="whitespace-pre-line wrap-anywhere">{fill(s.staffWrote, { words: problem.decision_reason })}</p> : null}
            {problem.done_by === "time" ? <p className="text-slate">{s.byTime}</p> : null}
            {problem.goods_to_look_at ? (
              <div className="space-y-2 border-t border-line pt-3">
                {/* Another piece was sent: of what was wrong the first one may be back (D-185). */}
                <h3 className="text-base font-bold">{piece ? s.firstTitle : s.goodsTitle}</h3>
                <p>{piece ? s.firstLead : s.goodsLead}</p>
                <GoodsBack {...forms} units={unitWords(t, items)} items={piece ? items.flatMap((item) => problem.goods.filter((one) => one.order_item_id === item.id).map((one) => ({ ...item, quantity: one.quantity }))) : items} />
              </div>
            ) : null}
          </>
        );
  return (
    <Note tone={stage === "done" ? "plain" : "problem"} as="section" className="space-y-3 text-sm" data-problem={stage}>
      <h2 className={HEADING}>{t.seller.problemTitle}</h2>
      <div className="space-y-1">
        <p className="font-semibold">{t.problemType[problem.problem_type as keyof typeof t.problemType] ?? problem.problem_type}</p>
        <p className="whitespace-pre-line wrap-anywhere">{problem.description}</p>
        <ProblemFacts problem={problem} items={items} digital={digital} shop lang={lang} t={t} />
      </div>
      {now}
      <ProblemTalk problem={problem} photos={photos} lang={lang} t={t} />
      {stage === "done" ? null : (
        <div className="space-y-4 border-t border-line pt-3">
          <ProblemMessageForm from={of} words={{ label: t.seller.problemReply, send: t.seller.send, sent: t.seller.answerSent, decided: t.orders.problemDecided }} t={{ apiErrors: t.apiErrors }} />
          <div className="space-y-2">
            <p className="text-slate">{t.orders.problemPhotoHint}</p>
            <PhotoUpload path={`/api/v1/seller/${sellerId}/orders/${order.id}/problem/photos`} label={t.orders.problemPhotoAdd} send={t.orders.problemPhotoSend} sent={t.orders.problemPhotoSent} decided={t.orders.problemDecided} t={{ apiErrors: t.apiErrors }} />
          </div>
        </div>
      )}
    </Note>
  );
}
