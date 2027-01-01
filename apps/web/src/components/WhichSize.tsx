import { fill } from "@/lib/i18n";
import { FIELD } from "@/lib/ui";
import type { SizedGoods } from "@/lib/which-size";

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
