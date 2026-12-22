import { describe, expect, it } from "vitest";

import { goesTo } from "./order-address";
import { ENDED } from "./order-progress";

// D-124: the order page says where the order goes, from the copy kept on it.

const ADDRESS = {
  address_id: null,
  recipient_name: "Demo Buyer",
  phone: "+251911000950",
  phone2: null,
  area_name_am: "ቦሌ መድኃኔዓለም",
  area_name_en: "Bole Medhanialem",
  landmark: "Behind the church",
  driver_notes: " Call first ",
};
const order = (over: object = {}) => ({ address: ADDRESS, is_digital: false, seller_orders: [{ delivery_method: "seller_rider", status: "placed" }], ...over });

describe("where an order goes", () => {
  it("names who receives it and where, in the page's language", () => {
    expect(goesTo(order(), "en")).toEqual({ who: "Demo Buyer · +251911000950", where: "Bole Medhanialem, Behind the church", notes: "Call first" });
    expect(goesTo(order(), "am")?.where).toBe("ቦሌ መድኃኔዓለም, Behind the church");
    expect(goesTo(order({ address: { ...ADDRESS, phone2: "+251911000951" } }), "en")?.who).toBe("Demo Buyer · +251911000950 · +251911000951");
  });
  it("says nothing when nothing is carried to a door", () => {
    expect(goesTo(order({ is_digital: true }), "en")).toBeNull();
    expect(goesTo(order({ seller_orders: [{ delivery_method: "shop_collection", status: "ready" }] }), "en")).toBeNull();
    // One part of two is delivered: the address counts.
    expect(goesTo(order({ seller_orders: [{ delivery_method: "shop_collection", status: "ready" }, { delivery_method: "partner_courier", status: "completed" }] }), "en")).not.toBeNull();
  });
  it("says nothing of what came to nothing: nobody goes there with it", () => {
    for (const status of ENDED) {
      expect(goesTo(order({ seller_orders: [{ delivery_method: "seller_rider", status }] }), "en"), status).toBeNull();
      expect(goesTo(order({ seller_orders: [{ delivery_method: "seller_rider", status }, { delivery_method: "shop_collection", status: "ready" }] }), "en"), status).toBeNull();
      expect(goesTo(order({ seller_orders: [{ delivery_method: "seller_rider", status }, { delivery_method: "seller_rider", status: "disputed" }] }), "en"), status).not.toBeNull();
    }
  });
  it("leaves out what the copy does not hold", () => {
    expect(goesTo(order({ address: { area_name_en: "Bole Medhanialem" } }), "en")).toEqual({ who: "", where: "Bole Medhanialem", notes: "" });
    expect(goesTo(order({ address: {} }), "en")).toBeNull();
  });
});
