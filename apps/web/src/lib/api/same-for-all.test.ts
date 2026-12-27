import { describe, expect, it } from "vitest";

import { rememberingFetch } from "./same-for-all";

const ORIGIN = "http://api:8000";

function api(answers: (request: Request) => Response | Promise<Response> = () => Response.json({ n: 1 })) {
  const asked: Request[] = [];
  const ask = async (request: Request) => {
    asked.push(request);
    return answers(request);
  };
  return { asked, ask };
}

const get = (path: string, cookie = "") => new Request(`${ORIGIN}${path}`, { headers: cookie ? { cookie } : {} });

describe("what is the same for everybody", () => {
  it("is asked once, also by those who ask while the answer is on its way", async () => {
    const { asked, ask } = api(async () => {
      await new Promise((done) => setTimeout(done, 5));
      return Response.json([{ slug: "phones" }]);
    });
    const fetch = rememberingFetch(ask, 5);
    const answers = await Promise.all([1, 2, 3].map(() => fetch(get("/api/v1/catalog/categories?lang=am"))));
    expect(await Promise.all(answers.map((one) => one.json()))).toEqual([1, 2, 3].map(() => [{ slug: "phones" }]));
    expect(asked).toHaveLength(1);
    await fetch(get("/api/v1/catalog/categories?lang=en"));
    expect(asked).toHaveLength(2); // another language is another question
  });

  it("is asked again after a few seconds, and never with anybody's cookies", async () => {
    let clock = 0;
    const { asked, ask } = api();
    const fetch = rememberingFetch(ask, 5, () => clock);
    await fetch(get("/api/v1/rules", "markx_session=secret"));
    clock = 4_999;
    await fetch(get("/api/v1/rules"));
    expect(asked).toHaveLength(1);
    expect(asked[0]!.headers.get("cookie")).toBeNull();
    clock = 5_000;
    await fetch(get("/api/v1/rules"));
    expect(asked).toHaveLength(2);
  });

  it("leaves everything of a person, every price of a product and every press alone", async () => {
    const { asked, ask } = api();
    const fetch = rememberingFetch(ask, 5);
    for (const path of ["/api/v1/me", "/api/v1/cart/count", "/api/v1/catalog/products/a/offers", "/api/v1/search?q=a"]) {
      await fetch(get(path, "markx_session=secret"));
      await fetch(get(path, "markx_session=secret"));
    }
    expect(asked).toHaveLength(8);
    expect(asked[0]!.headers.get("cookie")).toBe("markx_session=secret");
    await fetch(new Request(`${ORIGIN}/api/v1/rules`, { method: "POST" }));
    await fetch(new Request(`${ORIGIN}/api/v1/rules`, { method: "POST" }));
    expect(asked).toHaveLength(10);
  });

  it("keeps no failure", async () => {
    let fine = false;
    const { asked, ask } = api(() => {
      if (fine) return Response.json([]);
      if (asked.length === 1) throw new TypeError("fetch failed");
      return Response.json({ error: { code: "unavailable" } }, { status: 503 });
    });
    const fetch = rememberingFetch(ask, 5);
    await expect(fetch(get("/api/v1/rules"))).rejects.toThrow("fetch failed");
    expect((await fetch(get("/api/v1/rules"))).status).toBe(503);
    fine = true;
    expect((await fetch(get("/api/v1/rules"))).status).toBe(200);
  });

  it("tells nobody that somebody else has asked too often", async () => {
    let go = () => {};
    const { asked, ask } = api(async () => {
      if (asked.length > 1) return Response.json([1]);
      await new Promise<void>((resolve) => { go = resolve; });
      return Response.json({ error: { code: "rate_limited" } }, { status: 429 });
    });
    const fetch = rememberingFetch(ask, 5);
    const [first, second] = [fetch(get("/api/v1/rules")), fetch(get("/api/v1/rules"))];
    await new Promise((resolve) => setTimeout(resolve, 0));
    go();
    expect([(await first).status, (await second).status]).toEqual([429, 200]);
  });

  it("can be switched off", async () => {
    const { asked, ask } = api();
    const fetch = rememberingFetch(ask, 0);
    await fetch(get("/api/v1/rules"));
    await fetch(get("/api/v1/rules"));
    expect(asked).toHaveLength(2);
  });
});
