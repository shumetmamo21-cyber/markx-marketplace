// The letters of a figure in a tile (D-124).
import { describe, expect, it } from "vitest";

import { figureSize } from "./figure";
import { formatPrice } from "./format";

const SIZES = ["text-sm", "text-base", "text-lg", "text-xl", "text-2xl"];
/** What a figure takes on a line, in letters of the first size: each size is
 * that much larger, and a digit is a little more than half as wide as high. */
const REM: Record<string, number> = { "text-sm": 0.875, "text-base": 1, "text-lg": 1.125, "text-xl": 1.25, "text-2xl": 1.5 };

describe("the letters of a figure", () => {
  it("are the largest for a count, and smaller the longer an amount is", () => {
    expect(figureSize(12)).toBe("text-2xl");
    for (const lang of ["en", "am"] as const) {
      const sizes = [97_000, 12_500_000, 125_000_000, 1_250_000_000, 1_234_567_848].map((santim) => SIZES.indexOf(figureSize(formatPrice(santim, lang))));
      expect(sizes, lang).toEqual([3, 3, 2, 1, 0]);
    }
    expect(figureSize("None yet")).toBe("text-xl");
  });

  it("leave the longest part of an amount on one line of a tile on the smallest phone, in both languages", () => {
    for (const lang of ["en", "am"] as const) {
      for (const santim of [100, 99_999_900, 124_999_950, 1_234_567_848, 9_999_999_999]) {
        const amount = formatPrice(santim, lang);
        const digits = amount.replace(/[^\d.,]/g, "");
        // 112 pixels: half of a phone of 320, without the space around it.
        const wide = [...digits].reduce((sum, one) => sum + (/\d/.test(one) ? 0.65 : 0.35), 0) * (REM[figureSize(amount)] ?? 9) * 16;
        expect(wide, amount).toBeLessThan(112);
      }
    }
  });
});
