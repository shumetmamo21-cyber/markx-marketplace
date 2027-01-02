import { describe, expect, it, vi } from "vitest";

import { BRAND } from "../brand";
import { KEPT_CODES_DAYS, KEPT_KEY, type KeptOrder, MINE_KEY } from "./names";
import { startPhone } from "./start";
import { type Given, off, worker, type Words } from "./worker";

// The phone's own program (D-203), run as the browser runs it: as text, with nothing from outside.

const HOUSE = "https://shop.example";
const said = (lang: string): Words => ({ title: `${lang} no network`, lead: "lead", again: "again", orders: "orders", order: "Order {code}", asOf: "as of {when}", handover: "code", warning: "warning" });
const given: Given = { release: "r1", brand: BRAND, mine: MINE_KEY, kept: KEPT_KEY, days: KEPT_CODES_DAYS, words: { am: said("am"), en: said("en") }, gone: "/* gone */", style: "" };
const order = (more: Partial<KeptOrder> = {}): KeptOrder => ({ lang: "en", code: "MX-ABC234", at: Date.now(), when: "1 Jan 2027, 01:09", parts: [{ shop: "<b>Bole</b>", status: "On the way", code: "418203" }], ...more });

function box() {
  const kept = new Map<string, string>();
  return {
    kept,
    match: async (request: { url: string } | string) => (kept.has(typeof request === "string" ? request : request.url) ? new Response(kept.get(typeof request === "string" ? request : request.url)) : undefined),
    keys: async () => [...kept.keys()].map((url) => ({ url })),
    delete: async (request: { url: string }) => kept.delete(request.url),
    put: async (request: { url: string }, answer: Response) => void kept.set(request.url, await answer.text()),
  };
}
function phone(program: { toString: () => string }, ...more: unknown[]) {
  const heard: Record<string, (event: never) => void> = {};
  const boxes: Record<string, ReturnType<typeof box>> = { [MINE_KEY]: box(), [KEPT_KEY]: box() };
  const still = [{ close: vi.fn() }];
  const scope = {
    addEventListener: (event: string, does: (event: never) => void) => (heard[event] = does),
    skipWaiting: vi.fn(async () => undefined),
    clients: { claim: vi.fn(async () => undefined), matchAll: vi.fn(async () => [] as { url: string; focus: () => unknown }[]), openWindow: vi.fn(async () => null) },
    registration: { getNotifications: vi.fn(async () => still), showNotification: vi.fn(async () => undefined), unregister: vi.fn(async () => true), pushManager: { getSubscription: async () => ({ unsubscribe }), subscribe: vi.fn() } },
    caches: { has: async (name: string) => name in boxes, open: async (name: string) => boxes[name]!, delete: vi.fn(async (name: string) => delete boxes[name]) },
    location: { origin: HOUSE },
    fetch: vi.fn(async (): Promise<Response> => new Response("from the server")),
  };
  const unsubscribe = vi.fn(async () => true);
  new Function("self", ...more.map((_, at) => `a${at}`), `(${program.toString()})(self,${more.map((one) => JSON.stringify(one)).join(",")})`)(scope, ...more);
  /** What it does with one event. */
  const on = async (event: string, more_: object = {}) => {
    const waits: Promise<unknown>[] = [];
    let answer: Promise<Response> | Response | undefined;
    heard[event]!({ waitUntil: (done: Promise<unknown>) => waits.push(done), respondWith: (it: Promise<Response>) => (answer = it), ...more_ } as never);
    await Promise.all(waits);
    const said = answer ? await answer : undefined;
    await Promise.all(waits); // and what it began with the answer
    return said;
  };
  const asks = (path: string, { method = "GET", mode = "navigate" } = {}) => on("fetch", { request: { url: path.startsWith("http") ? path : HOUSE + path, method, mode }, preloadResponse: Promise.resolve(undefined) });
  return { scope, boxes, on, asks, unsubscribe, still };
}

describe("a page", () => {
  it("comes from the server as long as there is a network, and nothing of it is kept", async () => {
    const { asks, scope, boxes } = phone(worker, given);
    expect(await (await asks("/en/cart"))!.text()).toBe("from the server");
    expect(scope.fetch).toHaveBeenCalledOnce();
    expect(Object.values(boxes).map(({ kept }) => kept.size)).toEqual([0, 0]);
    // What a page loads, what the API gives and other sites are none of its business.
    for (const [path, how] of [["/_next/static/a.js", { mode: "no-cors" }], ["/api/v1/downloads/1", {}], ["/api/v1/cart", { mode: "cors" }], ["https://other.example/", {}]] as const) expect(await asks(path, how), path).toBeUndefined();
  });

  it("says in both languages that there is no network, and is asked for again by itself", async () => {
    const { asks, scope } = phone(worker, given);
    scope.fetch.mockRejectedValue(new TypeError());
    const html = await (await asks("/en/cart"))!.text();
    expect(html).toContain("am no network");
    expect(html).toContain("en no network");
    expect(html).toContain('lang="am"');
    expect(html).toContain('addEventListener("online",look)');
    expect(html).not.toContain("<ul>");
  });

  it("shows the code for the door that was seen before, at its own address alone", async () => {
    const { asks, scope, boxes } = phone(worker, given);
    scope.fetch.mockRejectedValue(new TypeError());
    boxes[MINE_KEY]!.kept.set(`${HOUSE}/en/orders/1`, JSON.stringify(order()));
    boxes[KEPT_KEY]!.kept.set(`${HOUSE}/am/track/2?signature=right`, JSON.stringify(order({ code: "MX-DEF567", lang: "am", parts: [{ shop: "B", status: "s", code: "900100" }] })));
    const mine = await (await asks("/en/orders/1"))!.text();
    expect(mine).toContain("418203");
    expect(mine).toContain("as of 1 Jan 2027, 01:09");
    expect(mine).not.toContain("900100");
    expect(mine).toContain("&#60;b&#62;Bole"); // the shop's name is words, and no page
    expect(await (await asks("/am/track/2?signature=right"))!.text()).toContain("900100");
    // Any other page lists them, without a code.
    for (const path of ["/am/track/2?signature=wrong", "/en"]) {
      const html = await (await asks(path))!.text();
      expect(html).toContain('href="/en/orders/1"');
      expect(html).not.toMatch(/418203|900100/);
    }
  });

  it("forgets what is too old", async () => {
    const { asks, scope, boxes } = phone(worker, given);
    scope.fetch.mockRejectedValue(new TypeError());
    boxes[KEPT_KEY]!.kept.set(`${HOUSE}/am/track/2`, JSON.stringify(order({ at: Date.now() - (KEPT_CODES_DAYS + 1) * 86_400_000 })));
    expect(await (await asks("/am/track/2"))!.text()).not.toContain("418203");
    expect(boxes[KEPT_KEY]!.kept.size).toBe(0);
  });

  it("forgets a guest's code some days after the goods should have arrived", async () => {
    const { asks, scope, boxes } = phone(worker, given);
    scope.fetch.mockRejectedValue(new TypeError());
    boxes[KEPT_KEY]!.kept.set(`${HOUSE}/am/track/2`, JSON.stringify(order({ until: Date.now() - 1 })));
    boxes[KEPT_KEY]!.kept.set(`${HOUSE}/am/track/3`, JSON.stringify(order({ until: Date.now() + 86_400_000 })));
    expect(await (await asks("/am/track/2"))!.text()).not.toContain("418203");
    expect([...boxes[KEPT_KEY]!.kept.keys()]).toEqual([`${HOUSE}/am/track/3`]);
  });

  it("forgets a guest's code once the order has ended, also when its page is never opened again", async () => {
    const { asks, scope, boxes } = phone(worker, given);
    const old = { at: Date.now() - 86_400_000 };
    for (const [id, more] of [["1", old], ["2", old], ["3", old], ["4", {}]] as const) boxes[KEPT_KEY]!.kept.set(`${HOUSE}/am/track/${id}?signature=s`, JSON.stringify(order(more)));
    const asked: string[] = [];
    scope.fetch.mockImplementation((async (to: string | { url: string }) => {
      if (typeof to !== "string") return new Response("from the server");
      asked.push(to);
      if (to.includes("/3")) return new Response("{}", { status: 403 });
      return new Response(JSON.stringify({ seller_orders: [{ handover_code: to.includes("/2") ? "418203" : null }] }));
    }) as never);
    await asks("/am");
    await asks("/am");
    // Ended, still on its way, a link that has ended, and one that was read a moment ago. Each asked once.
    expect(asked).toEqual(["1", "2", "3"].map((id) => `/api/v1/track/${id}?signature=s`));
    expect([...boxes[KEPT_KEY]!.kept.keys()]).toEqual(["2", "4"].map((id) => `${HOUSE}/am/track/${id}?signature=s`));
  });

  it("writes nothing old over a code that the page has kept while it was asking", async () => {
    const { asks, scope, boxes } = phone(worker, given);
    const at = `${HOUSE}/am/track/1?signature=s`;
    const { kept } = boxes[KEPT_KEY]!;
    kept.set(at, JSON.stringify(order({ at: Date.now() - 86_400_000 })));
    const two = order({ parts: [...order().parts, { shop: "Hawi", status: "On the way", code: "222222" }] });
    scope.fetch.mockImplementation((async (to: string | { url: string }) => {
      if (typeof to !== "string") return new Response("from the server");
      kept.set(at, JSON.stringify(two)); // a second shop has sent its goods, and the page shows both codes
      return new Response(JSON.stringify({ seller_orders: [{ handover_code: "418203" }, { handover_code: "222222" }] }));
    }) as never);
    await asks("/am");
    expect(JSON.parse(kept.get(at)!)).toMatchObject({ parts: two.parts, looked: expect.any(Number) as number });
  });

  it("keeps no code of an account when somebody signs in or out, and those of guests stay", async () => {
    for (const path of ["/api/v1/auth/sign-out", "/api/v1/auth/email/sign-in", "/api/v1/telegram-app/open"]) {
      const { asks, boxes } = phone(worker, given);
      expect(await asks(path, { method: "POST", mode: "cors" })).toBeUndefined();
      expect(Object.keys(boxes), path).toEqual([KEPT_KEY]);
    }
    const { asks, boxes } = phone(worker, given);
    await asks("/api/v1/cart/items/1", { method: "POST", mode: "cors" });
    expect(Object.keys(boxes)).toEqual([MINE_KEY, KEPT_KEY]);
  });
});

describe("the news", () => {
  it("that still stand on the screen go with whoever signs out", async () => {
    const { asks, still } = phone(worker, given);
    await asks("/api/v1/auth/email/sign-in", { method: "POST", mode: "cors" });
    expect(still[0]!.close).not.toHaveBeenCalled();
    await asks("/api/v1/auth/sign-out", { method: "POST", mode: "cors" });
    expect(still[0]!.close).toHaveBeenCalledOnce();
  });

  it("are shown as they came, under their own tag", async () => {
    const { on, scope } = phone(worker, given);
    await on("push", { data: { json: () => ({ title: "Order", body: "On the way", path: "/en/orders/1", lang: "en", tag: "n1" }) } });
    expect(scope.registration.showNotification).toHaveBeenCalledWith("Order", expect.objectContaining({ body: "On the way", tag: "n1", data: { path: "/en/orders/1" } }));
    // The browser asks for something to be shown, also when it cannot be read.
    await on("push", { data: { json: () => { throw new Error(); } } });
    expect(scope.registration.showNotification).toHaveBeenLastCalledWith(BRAND, expect.anything());
  });

  it("open a page of this site and never another one, and leave a page alone that is open", async () => {
    const { on, scope } = phone(worker, given);
    const press = async (path: unknown) => {
      scope.clients.openWindow.mockClear();
      await on("notificationclick", { notification: { close: () => undefined, data: { path } } });
      return (scope.clients.openWindow.mock.calls as unknown as string[][])[0]?.[0];
    };
    expect(await press("/en/orders/1")).toBe(`${HOUSE}/en/orders/1`);
    for (const path of ["https://evil.example/", "//evil.example/", "/\\evil.example", undefined, 7]) expect(await press(path), String(path)).toBe(`${HOUSE}/`);
    const focus = vi.fn();
    scope.clients.matchAll.mockResolvedValue([{ url: `${HOUSE}/en/checkout`, focus: vi.fn() }, { url: `${HOUSE}/en/orders/1`, focus }]);
    expect(await press("/en/orders/1")).toBeUndefined();
    expect(focus).toHaveBeenCalledOnce();
  });
});

it("switched off, it takes away what it kept, the yes to news, and itself", async () => {
  const { on, scope, boxes, unsubscribe } = phone(off, [MINE_KEY, KEPT_KEY]);
  await on("activate");
  expect(Object.keys(boxes)).toEqual([]);
  expect(unsubscribe).toHaveBeenCalledOnce();
  expect(scope.registration.unregister).toHaveBeenCalledOnce();
});

it("each page starts it, holds the browser's own question back, and leaves an old browser alone", () => {
  const heard: Record<string, (event: { preventDefault: () => void }) => void> = {};
  const dropped: string[] = [];
  const w = { caches: { delete: (name: string) => dropped.push(name) }, navigator: { serviceWorker: { controller: null, addEventListener: () => undefined, register: vi.fn(() => Promise.resolve({})) } }, addEventListener: (name: string, does: never) => (heard[name] = does) } as Record<string, unknown>;
  const run = (cookie: string, of: object, ended = false) => new Function("window", "document", startPhone(MINE_KEY, ended))(of, { cookie, addEventListener: () => undefined });
  run("markx_csrf=1", w);
  expect(dropped).toEqual([]);
  run("markx_lang=am", w); // nobody is signed in
  expect(dropped).toEqual([MINE_KEY]);
  run("markx_csrf=1", w, true); // the sign-in was ended on another phone
  expect(dropped).toEqual([MINE_KEY, MINE_KEY]);
  const preventDefault = vi.fn();
  heard.beforeinstallprompt!({ preventDefault });
  expect(preventDefault).toHaveBeenCalledOnce();
  expect(w.markxHome).toBeDefined();
  heard.load!({ preventDefault });
  expect((w.navigator as { serviceWorker: { register: unknown } }).serviceWorker.register).toHaveBeenCalledWith("/sw.js", { updateViaCache: "none" });
  expect(() => run("", { navigator: {}, addEventListener: () => undefined })).not.toThrow();
});
