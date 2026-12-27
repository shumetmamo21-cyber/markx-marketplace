import { describe, expect, it } from "vitest";

import { versionShown } from "./versions";

// D-123: a product's page opens with a version that can be bought.

const versions = [{ id: "64" }, { id: "128" }, { id: "256" }];
const offers = (...sold: [string, boolean][]) => sold.map(([variant_id, in_stock]) => ({ variant_id, in_stock }));

describe("the version a product's page shows", () => {
  it("is the one the address names, sold or not", () => {
    expect(versionShown(versions, offers(["128", true]), "256")?.id).toBe("256");
    expect(versionShown(versions, [], "64")?.id).toBe("64");
  });

  it("is the first that a shop can sell now, when the address names none of them", () => {
    // In the product's own order, not in the order of the offers.
    const some = offers(["256", true], ["64", false], ["128", true]);
    for (const named of ["", "gone"]) expect(versionShown(versions, some, named)?.id, named).toBe("128");
    expect(versionShown(versions, offers(["64", true], ["128", true]), "")?.id).toBe("64");
  });

  it("passes over one that only a shop has that is away (D-171)", () => {
    const some = [{ variant_id: "64", in_stock: true, takes_orders: false }, { variant_id: "128", in_stock: true, takes_orders: true }];
    expect(versionShown(versions, some, "")?.id).toBe("128");
    expect(versionShown(versions, some.slice(0, 1), "")?.id).toBe("64");
  });

  it("is the first of all when nobody can sell any", () => {
    expect(versionShown(versions, [], "")?.id).toBe("64");
    expect(versionShown(versions, offers(["256", false]), "")?.id).toBe("64");
    expect(versionShown([], [], "64")).toBeUndefined();
  });
});
