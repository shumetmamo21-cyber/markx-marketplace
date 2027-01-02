import type { components } from "./api/schema";
import { fill, type Messages } from "./i18n";

/** What a shop sells by (D-215): the piece, as everything was, or a pair, a kilo and so on. */
export type Unit = components["schemas"]["CartItemOut"]["unit"];
/** The words of it. A page sends only those that stand on it (`unitWords`): of pieces none. */
export type UnitWords = Partial<Messages["units"]>;

export const unitWords = (t: Pick<Messages, "units">, lines: readonly { unit: Unit }[]): UnitWords => {
  const here = new Set(lines.map(({ unit }) => unit));
  return Object.fromEntries(Object.entries(t.units).filter(([key]) => !key.startsWith("piece") && here.has(key.split("_")[0] as Unit)));
};

/** "kilos", as it stands behind the number; of pieces nothing. */
export const unitWord = (count: number, unit: Unit, units: UnitWords): string => (unit === "piece" ? "" : (units[`${unit}_${count === 1 ? "one" : "many"}`] ?? ""));

/** "3 kilos"; of pieces the number alone. */
export const howMany = (count: number, unit: Unit, units: UnitWords): string => `${count} ${unitWord(count, unit, units)}`.trim();

/** What stands before the name of the goods: "2 ×", or "3 kilos". */
export const times = (count: number, unit: Unit, units: UnitWords): string => (unit === "piece" ? `${count} ×` : howMany(count, unit, units));

/** "900 birr a kilo"; of a piece the price alone. */
export const priced = (price: string, unit: Unit, units: UnitWords): string => (unit === "piece" ? price : fill(units[`${unit}_price`] ?? "{price}", { price }));

/** How many things they are, for the small number on the cart: twelve glasses are twelve, and twelve
 * kilos of coffee are one (`catalog/units.py`). */
export const things = (lines: readonly { quantity: number; unit: Unit }[]): number => lines.reduce((sum, { quantity, unit }) => sum + (unit === "piece" || unit === "pair" || unit === "pack" ? quantity : 1), 0);

/** The lines of a cart, for `unitWords`. */
export const linesOf = (cart: { groups: readonly { items: readonly { unit: Unit }[] }[] } | undefined) => cart?.groups.flatMap((group) => group.items) ?? [];
