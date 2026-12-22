import { describe, expect, it } from "vitest";

import { found } from "./found";

const answered = (status: number, data?: unknown) => ({ data, response: new Response(null, { status }) });

function fault(answer: Parameters<typeof found>[0]): { digest?: string; message: string } {
  try {
    found(answer);
  } catch (error) {
    return error as { digest?: string; message: string };
  }
  throw new Error("nothing was thrown");
}

describe("what the API says about the thing a page is about (D-123)", () => {
  it("is the page's to show", () => {
    expect(found(answered(200, { name: "Phones" }))).toEqual({ name: "Phones" });
    expect(found(answered(200, []))).toEqual([]);
  });

  it("is 'not found' only when there is no such thing", () => {
    for (const status of [404, 422]) expect(fault(answered(status)).digest, String(status)).toBe("NEXT_HTTP_ERROR_FALLBACK;404");
  });

  it("is a fault, never 'not found' or 'nothing here', when the API could not answer", () => {
    for (const status of [429, 500, 502, 503]) {
      const error = fault(answered(status));
      expect(error.digest, String(status)).toBeUndefined();
      expect(error.message).toBe(`the API answered ${status}`);
    }
  });
});
