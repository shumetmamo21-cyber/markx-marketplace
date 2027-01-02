import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { countLabel } from "./cart-count";
import { itemsIn } from "./cart-items";

// D-123: the number on the header's cart.

describe("the number of items in the cart", () => {
  it("counts items, not lines, over every shop", () => {
    expect(itemsIn({ groups: [] })).toBe(0);
    expect(itemsIn({ groups: [{ items: [{ quantity: 2, unit: "piece" }, { quantity: 3, unit: "piece" }] }, { items: [{ quantity: 1, unit: "piece" }] }, { items: [] }] })).toBe(6);
  });

  it("counts twelve glasses as twelve, and twelve kilos of coffee as one thing (D-215)", () => {
    expect(itemsIn({ groups: [{ items: [{ quantity: 12, unit: "piece" }, { quantity: 12, unit: "kilo" }, { quantity: 2, unit: "pair" }] }] })).toBe(15);
  });

  it("has room for two digits", () => {
    expect([1, 99, 100, 2500].map(countLabel)).toEqual(["1", "99", "99+", "99+"]);
  });
});

/** The browser's channel between its tabs, without its delay. */
class Channel extends EventTarget {
  static open: Channel[] = [];
  constructor(readonly name: string) {
    super();
    Channel.open.push(this);
  }
  postMessage(data: unknown) {
    for (const other of Channel.open) {
      if (other !== this && other.name === this.name) other.dispatchEvent(new MessageEvent("message", { data }));
    }
  }
}

describe("telling every number", () => {
  /** A tab: a window and the site's code of its own. */
  const tab = async () => {
    const window = new EventTarget();
    vi.resetModules();
    const code = await import("./cart-count");
    const within = <T>(work: () => T): T => {
      vi.stubGlobal("window", window);
      return work();
    };
    return {
      follow: (seen: number[]) => within(() => code.followCartCount((items) => seen.push(items))),
      tell: (items: number) => within(() => code.tellCartCount(items)),
      tellOthers: (items: number) => within(() => code.tellOtherTabs(items)),
      within,
    };
  };
  beforeEach(() => vi.stubGlobal("BroadcastChannel", Channel));
  afterEach(() => {
    Channel.open = [];
    vi.unstubAllGlobals();
  });

  it("reaches all that follow on the page, once each, until they stop", async () => {
    const page = await tab();
    const [header, bar]: [number[], number[]] = [[], []];
    const stop = page.follow(header);
    page.follow(bar);
    page.tell(4);
    page.within(stop);
    page.tell(0);
    expect(header).toEqual([4]);
    expect(bar).toEqual([4, 0]);
  });

  it("reaches the browser's other tabs, which hold the same cart", async () => {
    const [one, two] = [await tab(), await tab()];
    const [first, second]: [number[], number[]] = [[], []];
    one.follow(first);
    const stop = two.follow(second);
    one.tell(2);
    two.tell(5);
    expect(first).toEqual([2, 5]);
    expect(second).toEqual([2, 5]);
    // What the server counted for one tab is news for the others only.
    one.tellOthers(0);
    expect(first).toEqual([2, 5]);
    expect(second).toEqual([2, 5, 0]);
    two.within(stop);
    one.tell(7);
    expect(second).toEqual([2, 5, 0]);
  });
});
