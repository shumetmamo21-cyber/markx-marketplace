import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";

import { EARLY_PRESS, EARLY_SAID, pressEarly, wake } from "./early-press";

// A page as the script at its top meets it: its listeners, a button, a form, a field.
type Listener = (event: object) => void;
function page() {
  const listeners = new Map<string, Listener>();
  const window = {} as Window;
  // Where the page says aloud that a press waits (D-137).
  const said = { textContent: "", getAttribute: (name: string) => (name === "data-words" ? "One moment" : null) };
  const document = { addEventListener: (kind: string, act: Listener) => listeners.set(kind, act), removeEventListener: (kind: string) => listeners.delete(kind), getElementById: (id: string) => (id === EARLY_SAID ? said : null) };
  Object.assign(window, { document });
  runInNewContext(EARLY_PRESS, { window, document });
  return { window, listeners, said, click: (target: object, event: object = {}) => listeners.get("click")?.(Object.assign(event, { target })), submit: (event: object) => listeners.get("submit")?.(event), type: (target: object) => listeners.get("input")?.({ target }) };
}
function button(more: object = {}) {
  const marks = new Set<string>();
  const self = { nodeName: "BUTTON", type: "button", form: null, isConnected: true, disabled: false, click: vi.fn(), marks, setAttribute: (name: string) => marks.add(name), removeAttribute: (name: string) => marks.delete(name), hasAttribute: () => false, closest: (): unknown => self, ...more };
  return self;
}
const form = (action: boolean, method = "post") => ({ method, hasAttribute: () => action, querySelector: () => null });

/** A text field as React has it: what is set through the field itself is known to
 * it, what is set past it is news. */
class Field {
  nodeName = "INPUT";
  type = "tel";
  isConnected = true;
  held = "";
  said: [string, string][] = [];
  get value() { return this.held; }
  set value(value: string) { this.held = value; }
  dispatchEvent(event: Event) { this.said.push([event.type, this.held]); return true; }
}

/** The page answers. */
function answers(window: Window) {
  wake(window);
  pressEarly(window);
  vi.runAllTimers();
}

describe("a press before the page answers (D-136)", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it("tells the page first what was typed, each field once", () => {
    const { window, click, type } = page();
    const [field, send] = [new Field(), button()];
    field.held = "0911";
    type(field);
    field.held = "0911000901";
    type(field);
    click(send);
    send.click.mockImplementation(() => expect(field.said).toEqual([["input", "0911000901"], ["change", "0911000901"]]));
    answers(window);
    expect(send.click).toHaveBeenCalledOnce();
    const gone = page();
    const lost = Object.assign(new Field(), { isConnected: false });
    gone.type(lost);
    answers(gone.window);
    expect(lost.said).toEqual([]);
  });

  it("chooses again what was chosen, and nothing that was not", () => {
    const { window, type } = page();
    const box = (kind: string, checked: boolean) => ({ nodeName: "INPUT", type: kind, isConnected: true, checked, click: vi.fn() });
    const [bank, telebirr, ticked, cleared] = [box("radio", true), box("radio", false), box("checkbox", true), box("checkbox", false)];
    for (const one of [bank, telebirr, ticked, cleared]) type(one);
    answers(window);
    expect([bank, telebirr, ticked, cleared].map((one) => [one.checked, one.click.mock.calls.length])).toEqual([[false, 1], [false, 0], [false, 1], [true, 1]]);
  });

  it("does not keep the press that woke the page, nor one before a link", () => {
    for (const how of ["woke it", "a link after it"]) {
      const { window, click } = page();
      const pressed = button();
      const event = {};
      click(pressed, event);
      if (how === "woke it") Object.assign(window, { event });
      else click(button({ nodeName: "A" }));
      answers(window);
      expect([pressed.marks.size, pressed.click.mock.calls.length], how).toEqual([0, 0]);
    }
  });

  it("waits, marked, and is done once when the page answers", () => {
    const { window, listeners, click } = page();
    const [first, second] = [button(), button()];
    click(first);
    click(second);
    click(second);
    expect([first.marks.size, second.marks.has("data-early")]).toEqual([0, true]);
    answers(window);
    answers(window);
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
    answers(window);
    expect(send.click).toHaveBeenCalledOnce();
  });

  it("leaves a button that opens a panel by itself alone: a second press would close it", () => {
    const { window, click } = page();
    const opens = button({ hasAttribute: (name: string) => name === "popovertarget" });
    click(opens);
    answers(window);
    expect([opens.marks.size, opens.click.mock.calls.length]).toEqual([0, 0]);
  });

  it("does nothing with a button that is gone or may not be pressed any more", () => {
    for (const more of [{ isConnected: false }, { disabled: true }]) {
      const { window, click } = page();
      const gone = button(more);
      click(gone);
      answers(window);
      expect(gone.click).not.toHaveBeenCalled();
    }
  });

  it("says aloud that it waits, until it is done or taken back (D-137)", () => {
    const { window, said, click } = page();
    expect(said.textContent).toBe("");
    click(button());
    expect(said.textContent).toBe("One moment");
    click(button({ nodeName: "A" }));
    expect(said.textContent, "a link pressed after it").toBe("");
    click(button());
    answers(window);
    expect(said.textContent, "done").toBe("");
    const woken = page();
    const event = {};
    woken.click(button(), event);
    Object.assign(woken.window, { event });
    wake(woken.window);
    expect(woken.said.textContent, "the page hears that press itself").toBe("");
    // The place for it is on every page, empty and polite, with the words of its language.
    const layout = readFileSync(new URL("../app/[lang]/layout.tsx", import.meta.url), "utf8");
    expect(layout).toMatch(/<p id=\{EARLY_SAID\} aria-live="polite" className="sr-only" data-words=\{t\.nav\.waits\}/);
    expect([en.nav.waits, am.nav.waits].every((words) => words.length > 10)).toBe(true);
  });

  it("stands at the top of every page, small", () => {
    expect(EARLY_PRESS.length).toBeLessThan(2_500);
    const layout = readFileSync(new URL("../app/[lang]/layout.tsx", import.meta.url), "utf8");
    expect(layout.indexOf("EARLY_PRESS }")).toBeGreaterThan(0);
    expect(layout.indexOf("EARLY_PRESS }")).toBeLessThan(layout.indexOf("{children}"));
  });
});
