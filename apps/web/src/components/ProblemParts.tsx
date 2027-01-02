import type { components } from "@/lib/api/schema";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { type Item, type Problem, reasonBy, wishText, wouldFit, wrongGoods } from "@/lib/settling";

import { NotLoaded } from "./NotLoaded";
import { ProblemPhotos } from "./ProblemPhotos";

// What both sides read of a problem. In a file of its own: with the buyer's card (`ProblemCard`) come the forms
// with which a buyer answers, and a shop's page of an order has no room for what no shop uses (D-214).

type Photo = components["schemas"]["ProblemPhotoOut"];

/** What was reported: the kind, which goods, and what the buyer would like. For every side. */
export function ProblemFacts({ problem, items, digital, shop = false, lang, t }: { problem: Problem; items: Item[]; digital: boolean; shop?: boolean; lang: Locale; t: Pick<Messages, "settle" | "units"> }) {
  const s = t.settle;
  const goods = wrongGoods(problem, items, lang, t.units);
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
