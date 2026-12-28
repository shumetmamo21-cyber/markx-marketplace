import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { proxy } from "@/proxy";

const ask = (path: string, cookie?: string) => proxy(new NextRequest(`https://markx.example${path}`, { headers: cookie ? { cookie } : {} }));

describe("the switch for smaller pictures is gone (D-179)", () => {
  it("and what a browser remembered of it goes with the first page it opens", () => {
    const set = ask("/en", "markx_lite=1; markx_lang=en").headers.getSetCookie();
    expect(set).toHaveLength(1);
    expect(set[0]).toMatch(/^markx_lite=;.*(Expires=Thu, 01 Jan 1970|Max-Age=0)/i);
    expect(ask("/", "markx_lite=1").headers.getSetCookie()).toHaveLength(1); // also where the address sends one on
    expect(ask("/en", "markx_lang=en").headers.getSetCookie()).toEqual([]);
  });
  it("and its address is no page any more", () => {
    expect(ask("/en/lite?on=1").status).toBe(404);
  });
});
