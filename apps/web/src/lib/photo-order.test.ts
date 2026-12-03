import { describe, expect, it } from "vitest";

import { moveItem } from "./photo-order";

describe("putting a product's photos in order (D-113)", () => {
  it("moves one photo up or down and keeps every other in its order", () => {
    expect(moveItem(["a", "b", "c", "d"], 2, 1)).toEqual(["a", "c", "b", "d"]);
    expect(moveItem(["a", "b", "c", "d"], 0, 1)).toEqual(["b", "a", "c", "d"]);
    expect(moveItem(["a", "b", "c", "d"], 3, 0)).toEqual(["d", "a", "b", "c"]);
  });

  it("leaves the list as it was for a move off either end, and never changes the original", () => {
    const photos = ["a", "b", "c"] as const;
    expect(moveItem(photos, 0, -1)).toEqual(["a", "b", "c"]);
    expect(moveItem(photos, 2, 3)).toEqual(["a", "b", "c"]);
    expect(moveItem(photos, 1, 1)).toEqual(["a", "b", "c"]);
    expect(photos).toEqual(["a", "b", "c"]);
  });
});
