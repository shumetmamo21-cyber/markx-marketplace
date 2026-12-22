// D-124: the time a shop has left to answer an order, as its browser says it.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** What a component reads: before the page is awake the server's word, then the browser's. */
let awake = true;
vi.mock("react", async (original) => ({ ...(await original<object>()), useSyncExternalStore: (_: unknown, browser: () => unknown, server: () => unknown) => (awake ? browser() : server()) }));

import { Countdown } from "./Countdown";

const NOW = "2026-12-22T09:00:00Z";
const says = (deadline: string) => renderToStaticMarkup(createElement(Countdown, { deadline, byText: "by then", leftText: "{minutes} min left", lateText: "late" })).replace(/<[^>]*>/g, "");

describe("the time left to answer", () => {
  beforeEach(() => {
    awake = true;
    vi.useFakeTimers({ now: new Date(NOW), toFake: ["Date"] });
  });
  afterEach(() => void vi.useRealTimers());

  it("is counted in minutes in its last hour, a time of day before that (an order of the evening is due the next morning), and over once the moment has come", () => {
    expect(says("2026-12-22T09:01:00Z")).toBe("1 min left");
    expect(says("2026-12-22T10:00:00Z")).toBe("60 min left");
    expect(says("2026-12-22T10:01:00Z")).toBe("by then");
    expect(says("2026-12-23T06:00:00Z")).toBe("by then");
    expect(says(NOW)).toBe("late");
    expect(says("2026-12-22T08:00:00Z")).toBe("late");
    // Until the page is awake it is the time of day: the server does not
    // know the reader's clock.
    awake = false;
    for (const deadline of ["2026-12-22T09:01:00Z", "2026-12-22T08:00:00Z"]) expect(says(deadline)).toBe("by then");
  });
});
