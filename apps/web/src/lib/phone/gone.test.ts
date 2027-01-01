import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { gone } from "./gone";

// What a page does by itself when its network comes back (D-203), and above all what it does not.

const WORDS = { am: { gone: "የለም", back: "ተመለሰ" }, en: { gone: "gone", back: "back" } };

function page() {
  const heard: Record<string, ((event: object) => void)[]> = {};
  const listen = { addEventListener: (name: string, does: (event: object) => void) => void (heard[name] ??= []).push(does) };
  const button = (kind: string) => {
    const it = { kind, offsetParent: {}, click: vi.fn(), setAttribute: (_: string, to: string) => (it.kind = to) };
    return it;
  };
  const order = button("itself");
  const price = button("");
  const said: string[] = [];
  const element = () => ({ style: {}, setAttribute: () => undefined, remove: () => undefined, replaceChildren: (...lines: { textContent: string }[]) => said.push(lines[0]!.textContent) });
  const d = {
    ...listen,
    documentElement: { lang: "en" },
    body: { append: () => undefined },
    createElement: element,
    querySelectorAll: (which: string) => (which.includes("itself") ? [order, price].filter((one) => one.kind === "itself") : []),
  };
  const w = { ...listen };
  const net = { on: true };
  vi.stubGlobal("fetch", vi.fn(async () => { if (!net.on) throw new TypeError(); return { ok: true }; }));
  gone(w as never, d as never, WORDS, { ink: "", mint: "", line: "" });
  const does = (name: string, event: object = {}) => heard[name]?.forEach((one) => one(event));
  return { net, does, order, price, said };
}

describe("when the network is back", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
  const later = (seconds: number) => vi.advanceTimersByTimeAsync(seconds * 1000);

  it("only what may be sent by itself is, and a price waits for a press", async () => {
    const { net, does, order, price, said } = page();
    net.on = false;
    does("offline");
    await later(30);
    expect(order.click).not.toHaveBeenCalled();
    net.on = true;
    does("online");
    await later(1);
    expect(order.click).toHaveBeenCalledOnce();
    expect(price.click).not.toHaveBeenCalled();
    expect(said).toEqual(["gone", "back"]);
  });

  it("nothing goes by itself once something was changed, or after ten minutes", async () => {
    for (const what of ["typed", "late"]) {
      const { net, does, order } = page();
      net.on = false;
      does("offline");
      if (what === "typed") does("input", { isTrusted: true });
      await later(what === "late" ? 601 : 5);
      net.on = true;
      does("online");
      await later(120);
      expect(order.click, what).not.toHaveBeenCalled();
    }
  });

  it("a second time an hour later, in the same tab, it is sent as well", async () => {
    const { net, does, order } = page();
    for (const time of [1, 2]) {
      net.on = false;
      does("offline");
      await later(20);
      net.on = true;
      does("online");
      await later(3600);
      expect(order.click).toHaveBeenCalledTimes(time);
    }
  });

  it("whoever tries by hand begins anew", async () => {
    const { does, order } = page();
    order.click.mockImplementation(() => does("markx-lost"));
    does("markx-lost");
    await later(100);
    expect(order.click).toHaveBeenCalledTimes(3);
    does("click", { isTrusted: true, target: { closest: () => ({}) } });
    does("markx-lost");
    await later(3);
    expect(order.click).toHaveBeenCalledTimes(4);
  });

  it("a call that always breaks off is sent three times more, ever later, and nobody hears of a network", async () => {
    const { does, order, said } = page();
    order.click.mockImplementation(() => does("markx-lost"));
    does("markx-lost");
    await later(3);
    expect(order.click).toHaveBeenCalledTimes(1);
    await later(6);
    expect(order.click).toHaveBeenCalledTimes(1);
    await later(3);
    expect(order.click).toHaveBeenCalledTimes(2);
    await later(3600);
    expect(order.click).toHaveBeenCalledTimes(3);
    expect(said).toEqual([]);
    // A failure an hour later is another one.
    does("markx-lost");
    await later(3);
    expect(order.click).toHaveBeenCalledTimes(4);
  });
});
