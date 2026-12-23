import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

import { describe, expect, it, vi } from "vitest";

import { EARLY_PRESS, pressEarly } from "./early-press";

// A page as the script at its top meets it: two listeners, a button, a form.
type Listener = (event: object) => void;
function page() {
  const listeners = new Map<string, Listener>();
  const window = {} as Window;
  const document = { addEventListener: (kind: string, act: Listener) => listeners.set(kind, act), removeEventListener: (kind: string) => listeners.delete(kind) };
  runInNewContext(EARLY_PRESS, { window, document });
  return { window, listeners, click: (target: object) => listeners.get("click")?.({ target }), submit: (event: object) => listeners.get("submit")?.(event) };
}
function button(more: object = {}) {
  const marks = new Set<string>();
  const self = { type: "button", form: null, isConnected: true, disabled: false, click: vi.fn(), marks, setAttribute: (name: string) => marks.add(name), removeAttribute: (name: string) => marks.delete(name), hasAttribute: () => false, closest: (): unknown => self, ...more };
  return self;
}
const form = (action: boolean, method = "post") => ({ method, hasAttribute: () => action, querySelector: () => null });

describe("a press before the page answers (D-136)", () => {
  it("waits, marked, and is done once when the page answers", () => {
    const { window, listeners, click } = page();
    const [first, second] = [button(), button()];
    click(first);
    click(second);
    click(second);
    expect([first.marks.size, second.marks.has("data-early")]).toEqual([0, true]);
    pressEarly(window);
    pressEarly(window);
    expect([first.click.mock.calls.length, second.click.mock.calls.length, second.marks.size, listeners.size]).toEqual([0, 1, 0, 0]);
  });

  it("keeps a form without an address, and leaves the others to the browser", () => {
    const { window, click, submit } = page();
    const send = button({ type: "submit", form: {} });
    click(send);
    expect(send.marks.size, "before the browser has looked at what was typed").toBe(0);
    const kept = { target: form(false), submitter: send, preventDefault: vi.fn() };
    submit(kept);
    expect(kept.preventDefault).toHaveBeenCalledOnce();
    for (const target of [form(true, "get"), form(false, "dialog")]) {
      const free = { target, submitter: button(), preventDefault: vi.fn() };
      submit(free);
      expect(free.preventDefault).not.toHaveBeenCalled();
    }
    pressEarly(window);
    expect(send.click).toHaveBeenCalledOnce();
  });

  it("leaves a button that opens a panel by itself alone: a second press would close it", () => {
    const { window, click } = page();
    const opens = button({ hasAttribute: (name: string) => name === "popovertarget" });
    click(opens);
    pressEarly(window);
    expect([opens.marks.size, opens.click.mock.calls.length]).toEqual([0, 0]);
  });

  it("does nothing with a button that is gone or may not be pressed any more", () => {
    for (const more of [{ isConnected: false }, { disabled: true }]) {
      const { window, click } = page();
      const gone = button(more);
      click(gone);
      pressEarly(window);
      expect(gone.click).not.toHaveBeenCalled();
    }
  });

  it("stands at the top of every page, small", () => {
    expect(EARLY_PRESS.length).toBeLessThan(2_000);
    const layout = readFileSync(new URL("../app/[lang]/layout.tsx", import.meta.url), "utf8");
    expect(layout.indexOf("EARLY_PRESS }")).toBeGreaterThan(0);
    expect(layout.indexOf("EARLY_PRESS }")).toBeLessThan(layout.indexOf("{children}"));
  });
});
