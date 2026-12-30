import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { type Opening, openingWords, sayWhen } from "./shop-hours";

// D-171: what a buyer reads of a shop's hours before ordering.

const SUNDAY = new Date("2027-01-03T07:00:00Z"); // ten in the morning in Addis Ababa
const closed: Opening = { state: "closed", closes_at: null, opens_at: "2027-01-04T05:30:00Z", back_on: null, takes_orders: true, orders_from: null, rest_day_en: null, rest_day_am: null };
const say = (over: Partial<Opening> = {}, now = SUNDAY) => [openingWords({ ...closed, ...over }, "en", en.opening, now).words, openingWords({ ...closed, ...over }, "am", am.opening, now).words];

describe("what is said of a shop's hours", () => {
  it("is when it opens and answers, in Amharic with the Ethiopian clock", () => {
    expect(say()).toEqual(["Closed now. It opens tomorrow at 8:30 and answers then.", "አሁን ዝግ ነው። ነገ ጥዋት 2:30 ይከፈታል፤ ያኔ መልስ ይሰጣል።"]);
    expect(say({ state: "open", opens_at: null })).toEqual(["Open now", "አሁን ክፍት ነው"]);
    expect(openingWords({ ...closed, state: "open" }, "en", en.opening).good).toBe(true);
  });

  it("names the day of rest, and a day that is further away with its weekday", () => {
    expect(say({ rest_day_en: "Christmas", rest_day_am: "ገና", opens_at: "2027-01-08T05:30:00Z" })).toEqual([
      "Closed now: Christmas. It opens on Friday, 8 January at 8:30 and answers then.",
      "አሁን ዝግ ነው፦ ገና። ዓርብ፣ 30 ታኅሣሥ (8/1) ጥዋት 2:30 ይከፈታል፤ ያኔ መልስ ይሰጣል።",
    ]);
  });

  it("says from when an order can be placed again, and for a shop that is away its day", () => {
    const [far] = say({ takes_orders: false, opens_at: "2027-01-09T05:30:00Z", orders_from: "2027-01-06T05:30:00Z" });
    expect(far).toBe("Closed now. It opens on Saturday, 9 January at 8:30. You can order again on Wednesday, 6 January at 8:30.");
    const [open] = say({ state: "open", takes_orders: false, orders_from: "2027-01-06T05:30:00Z" });
    expect(open).toBe("Open now, but it closes for long before it could answer. You can order again on Wednesday, 6 January at 8:30.");
    expect(say({ state: "away", takes_orders: false, back_on: "2027-01-09" })[0]).toBe("This shop is away. It is back on Saturday, 9 January, and you can order then.");
    expect(say({ state: "away", takes_orders: false })[0]).toBe("This shop takes no orders at the moment.");
  });

  it("goes by the day in Addis Ababa, also around midnight", () => {
    // Eleven at night on Sunday in Addis Ababa: half past eight in the morning is tomorrow.
    expect(sayWhen("2027-01-04T05:30:00Z", "en", en.opening, new Date("2027-01-03T20:00:00Z"))).toBe("tomorrow at 8:30");
    expect(sayWhen("2027-01-04T05:30:00Z", "en", en.opening, new Date("2027-01-03T21:30:00Z"))).toBe("today at 8:30");
    // When a day begins, only the day is said.
    expect(sayWhen("2027-01-03T21:00:00Z", "en", en.opening, SUNDAY)).toBe("tomorrow");
    expect(sayWhen("2027-01-07T21:00:00Z", "am", am.opening, SUNDAY)).toBe("ዓርብ፣ 30 ታኅሣሥ (8/1)");
  });
});
