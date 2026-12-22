/** The size of the letters of a figure in a tile (D-124). An amount is longer
 * than a count, and one of millions longer still: each is a size smaller, so
 * that its digits stay on one line of a tile half as wide as a phone. */
export function figureSize(value: string | number): string {
  if (typeof value === "number") return "text-2xl";
  const { length } = value.replace(/[^\d.,]/g, "");
  return length < 8 ? "text-xl" : length < 10 ? "text-lg" : length < 12 ? "text-base" : "text-sm";
}
