import { describe, expect, it } from "vitest";

import { allowed } from "./found";

const answered = (status: number, data?: unknown) => ({ data, response: new Response(null, { status }) });

describe("a screen that not every role in a shop may open (D-124)", () => {
  it("is refused in words, and only when the API refuses it", () => {
    expect(allowed(answered(403))).toBeNull();
    expect(allowed(answered(200, []))).toEqual([]);
  });

  it("is otherwise read like every page: gone is gone, and a fault is a fault", () => {
    expect(() => allowed(answered(404))).toThrow(/404/);
    expect(() => allowed(answered(500))).toThrow("the API answered 500");
  });
});
