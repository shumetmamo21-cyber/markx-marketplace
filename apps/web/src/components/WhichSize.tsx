import type { components } from "@/lib/api/schema";
import { fill } from "@/lib/i18n";
import { FIELD } from "@/lib/ui";

/** A line of an order whose product comes in several sizes (D-209). `bought`: the offer of the one that was
 * bought; `other`: the one that was chosen in its place. */
export type SizedGoods = { id: string; title: string; bought: string; pieces: number; sizes: components["schemas"]["SizeThereOut"][]; other: string | null };

export const sizesChosen = (goods: SizedGoods[], form: FormData) => Object.fromEntries(goods.map((one) => [one.id, String(form.get(`size-${one.id}`) ?? "")]));

/** Those lines of a problem, for the two forms. */
export const sizedGoods = (problem: Pick<components["schemas"]["ProblemOut"], "goods" | "instead">, items: { id: string; title: string; offer_id: string }[]): SizedGoods[] =>
  (problem.instead ?? []).flatMap((one) => {
    const item = items.find(({ id }) => id === one.order_item_id);
    const pieces = problem.goods.find((each) => each.order_item_id === one.order_item_id)?.quantity ?? 1;
    return item && one.sizes?.length ? [{ id: item.id, title: item.title, bought: item.offer_id, pieces, sizes: one.sizes, other: one.other_offer_id ?? null }] : [];
  });

/** Which size comes as the other piece: for the shop that offers it, and for staff who decide it. What is
 * chosen already is held, so it may be chosen again with none left. */
export function WhichSize({ goods, ask, left }: { goods: SizedGoods[]; ask: string; left: string }) {
  return goods.map((one) => {
    const fits = one.sizes.filter((size) => size.available >= one.pieces || size.offer_id === one.other);
    const chosen = [one.other, one.bought].find((id) => fits.some((size) => size.offer_id === id)) ?? "";
    return (
      <label key={one.id} className="block space-y-1" data-which-size="">
        <span className="font-semibold wrap-anywhere">{ask}{goods.length > 1 ? ` (${one.title})` : ""}</span>
        <select name={`size-${one.id}`} required defaultValue={chosen} className={FIELD}>
          {chosen ? null : <option value="" disabled>–</option>}
          {fits.map((size) => <option key={size.offer_id} value={size.offer_id}>{fill(left, { which: size.label, count: size.available })}</option>)}
        </select>
      </label>
    );
  });
}
