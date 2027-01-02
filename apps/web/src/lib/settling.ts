import type { components } from "./api/schema";
import { formatDateTime, formatPrice } from "./format";
import { fill, listed, type Locale, type Messages } from "./i18n";
import { times, type Unit, type UnitWords } from "./units";

// How a problem is settled between shop and buyer (D-176), in words. Who has to act, and until when, is
// the API's own.

export type Problem = components["schemas"]["ProblemOut"];
export type Item = { id: string; title: string; variant_label?: string | null; quantity: number; unit: Unit; digital_delivery?: string | null; sizes?: components["schemas"]["SizeThereOut"][] };
type Instead = Problem["instead"];
/** Another size in the place of the one that was bought (D-209): "Size 42". */
const otherSizes = (instead: Instead | undefined, lang: Locale) => listed([...new Set((instead ?? []).flatMap((one) => one.other_label || []))], lang);
type T = Pick<Messages, "settle">;

/** The shop's time to answer (`orders/settling.py`; `settling.test.ts` holds both to it). */
export const ANSWER_HOURS = 48;
export const SILENT_DAYS = 3;
const DAY = 24 * 60 * 60 * 1000;
/** After these days without a word it goes on without the buyer. */
const silentFrom = (since: string) => new Date(new Date(since).getTime() + SILENT_DAYS * DAY).toISOString();

/** What the buyer gets: "7,000 birr back". */
export function offerText(offer: NonNullable<Problem["offer"]>, digital: boolean, lang: Locale, t: T, instead?: Instead): string {
  const s = t.settle;
  const amount = offer.amount_santim ? formatPrice(offer.amount_santim, lang) : "";
  const other = otherSizes(instead, lang);
  if (offer.way === "another_piece") return digital ? s.way_another_digital : `${s.way_another_piece}${other ? ` (${other})` : ""}`;
  if (offer.way === "part_back") return fill(s.way_part_back, { amount });
  return fill(digital ? s.way_all_back_digital : s.way_all_back, { amount });
}

/** The goods that are wrong: "2 × Phone, 1 × Case". */
export function wrongGoods(problem: Problem, items: Item[], lang: Locale, units: UnitWords): string {
  const unit = new Map(items.map((item) => [item.id, item.unit]));
  const names = new Map(items.map((item) => [item.id, `${item.title}${item.variant_label ? ` (${item.variant_label})` : ""}`]));
  return listed(problem.goods.map((one) => `${times(one.quantity, unit.get(one.order_item_id) ?? "piece", units)} ${names.get(one.order_item_id) ?? ""}`), lang);
}

export function wishText(wish: Problem["wish"], digital: boolean, t: T): string {
  return wish === "another_piece" && digital ? t.settle.wish_another_digital : t.settle[`wish_${wish}`];
}

/** Until when something is expected of somebody, as the page says it. How long a buyer may say nothing
 * is MarkX's own answer (D-181): another piece for another town has the days of the way on top. */
export function until(problem: Problem, lang: Locale): string {
  if (problem.stage === "shop" && problem.answer_due_at) return formatDateTime(problem.answer_due_at, lang);
  if (problem.stage === "doing" && problem.do_by) return formatDateTime(problem.do_by, lang);
  if (problem.stage === "buyer" && problem.offer?.offered_at) return formatDateTime(problem.silent_at ?? silentFrom(problem.offer.offered_at), lang);
  if (problem.stage === "check" && problem.said_done_at) return formatDateTime(problem.silent_at ?? silentFrom(problem.said_done_at), lang);
  return formatDateTime(problem.decision_due_at, lang);
}

/** How it ended. `decision`: MarkX's words for each decision, to whoever reads the page. */
export function endText(problem: Problem, digital: boolean, lang: Locale, t: Pick<Messages, "settle" | "orders">, decision: Partial<Record<string, string>>): string {
  const { offer } = problem;
  // Decided before the shop could answer in this way, or the sale stands.
  if (problem.decision === "no_action" || !offer || offer.way === "none") return fill(t.orders.problemDecision, { decision: decision[problem.decision ?? ""] ?? "" });
  return fill(t.settle.endedAs, { offer: offerText(offer, digital, lang, t, problem.instead) });
}

/** The size that the buyer would like, before the shop has answered (D-209). */
export const wouldFit = (problem: Problem, lang: Locale) => (problem.offer ? "" : otherSizes(problem.instead, lang));

/** Whose words `offer.reason` are: the shop's, until staff have decided. */
export const reasonBy = (problem: Problem): "shop" | "staff" => (problem.settled_by === "staff" ? "staff" : "shop");

// What the shop's forms send to the browser of MarkX's words: only their own.
const SHOP_WORDS = [
  "shopTitle", "offerPiece", "offerDigital", "noPiece", "offerPart", "offerPartHow", "offerPartHint", "badPart", "offerAll", "offerAllHint", "offerGoodsBack", "offerNone", "offerNoneHint", "offerWords",
  "offerWordsNone", "offerSend", "offerSent", "shopChange", "back", "paidBack", "pieceThere", "keyFor", "saidDone", "goodsGood", "goodsNone", "goodsSaid", "moved", "sendWhich", "sizeFree",
] as const satisfies readonly (keyof Messages["settle"])[];
export type ShopProblemWords = Pick<Messages["settle"], (typeof SHOP_WORDS)[number]>;
export const shopProblemWords = (t: Pick<Messages, "settle">) => Object.fromEntries(SHOP_WORDS.map((key) => [key, t.settle[key]])) as ShopProblemWords;
