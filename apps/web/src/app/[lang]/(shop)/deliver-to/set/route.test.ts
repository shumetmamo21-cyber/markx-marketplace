// "Where should the goods go?" is answered with a plain form (D-180): also without a script.
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { readPlace, writePlace } from "@/lib/my-place";

import { POST } from "./route";

const HAWASSA = { zone: "hawassa", area: "0190a000-0000-7000-8000-000000000001", en: "Hawassa", am: "ሐዋሳ" };
const ELSEWHERE = { ...HAWASSA, zone: "other_oromia", en: "Another place in Oromia", am: "ሌላ ቦታ በኦሮሚያ" };

async function send(fields: Record<string, string>, headers: Record<string, string> = {}, lang = "en") {
  const answer = await POST(new NextRequest(`http://markx.test/${lang}/deliver-to/set`, { method: "POST", body: new URLSearchParams(fields), headers }), { params: Promise.resolve({ lang }) });
  const cookie = answer.headers.get("set-cookie");
  return { status: answer.status, to: answer.headers.get("location"), cookie, place: cookie ? readPlace(/^markx_place=([^;]*)/.exec(cookie)?.[1]) : undefined };
}

describe("the answer to where the goods should go", () => {
  it("remembers the place, and leads back to the page it was asked on", async () => {
    const said = await send({ to: writePlace(HAWASSA), next: "/en/p/tecno?variant=v2" });
    expect(said).toMatchObject({ status: 303, to: "/en/p/tecno?variant=v2", place: HAWASSA });
    expect(said.cookie).not.toContain("Secure");
    expect((await send({ to: writePlace(HAWASSA) }, { "x-forwarded-proto": "https" })).cookie).toContain("; Secure");
  });
  it("calls a town that is not on the list as it was typed, and asks again while it has no name", async () => {
    expect(await send({ to: writePlace(ELSEWHERE), typed: " Shakiso ", next: "/en/cart" })).toMatchObject({ to: "/en/cart", place: { ...ELSEWHERE, en: "Shakiso", am: "Shakiso", typed: true } });
    expect(await send({ to: writePlace(ELSEWHERE), typed: "", next: "/en/cart" })).toEqual({ status: 303, to: "/en/deliver-to?other=1&next=%2Fen%2Fcart", cookie: null, place: undefined });
  });
  it("forgets it when that is asked", async () => {
    expect((await send({ forget: "1" })).cookie).toMatch(/^markx_place=; Path=\/; Max-Age=0/);
  });
  it("changes nothing for another site, for nonsense, and never leads away", async () => {
    expect(await send({ to: writePlace(HAWASSA) }, { "sec-fetch-site": "cross-site" })).toMatchObject({ status: 303, to: "/en", cookie: null });
    expect(await send({ to: "x~y" })).toMatchObject({ to: "/en", cookie: null });
    for (const next of ["https://evil.example", "//evil.example", "/\\evil.example"]) expect((await send({ to: writePlace(HAWASSA), next }, {}, "am")).to, next).toBe("/am");
  });
});
