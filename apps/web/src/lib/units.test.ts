import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { UNITS } from "./unit-list";
import { howMany, priced, things, times, unitWord, unitWords } from "./units";

// D-215: what a shop sells by. That the words are those of every message, a test of the API says
// (`test_d215_units.py`).
describe("what a shop sells by", () => {
  it("leaves everything that is sold by the piece as it was", () => {
    expect(priced("ETB 900", "piece", {})).toBe("ETB 900");
    expect(times(2, "piece", {})).toBe("2 ×");
    expect(howMany(3, "piece", {})).toBe("3");
    expect(unitWord(3, "piece", en.units)).toBe("");
  });
  it("says it with every price and every number", () => {
    expect([priced("ETB 900", "kilo", en.units), times(3, "kilo", en.units), times(1, "kilo", en.units)]).toEqual(["ETB 900 a kilo", "3 kilos", "1 kilo"]);
    expect([priced("900 ብር", "kilo", am.units), times(3, "kilo", am.units)]).toEqual(["በኪሎ 900 ብር", "3 ኪሎ"]);
    for (const t of [en, am]) for (const unit of UNITS) if (unit !== "piece") expect(priced("P", unit, t.units)).not.toBe("P");
  });
  it("sends a page only the words that stand on it", () => {
    expect(unitWords(en, [{ unit: "piece" }])).toEqual({});
    expect(Object.keys(unitWords(en, [{ unit: "piece" }, { unit: "metre" }])).sort()).toEqual(["metre_many", "metre_one", "metre_price"]);
  });
  it("counts what is weighed as one thing", () => {
    expect(things([{ quantity: 24, unit: "piece" }, { quantity: 12, unit: "kilo" }])).toBe(25);
  });
});
