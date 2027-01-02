import type { Unit } from "./units";

/** What a shop may choose, in this order. Apart from the words of it: only the forms of a shop need all of them. */
export const UNITS = ["piece", "pair", "pack", "kilo", "quintal", "litre", "metre"] as const satisfies readonly Unit[];
