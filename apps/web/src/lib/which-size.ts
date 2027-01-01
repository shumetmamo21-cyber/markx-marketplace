import type { components } from "./api/schema";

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
