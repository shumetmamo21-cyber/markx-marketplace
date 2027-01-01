import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";

import { awake, EARLY_PRESS, EARLY_SAID, pressEarly, wake } from "./early-press";

// A page as the script at its top meets it: its listeners, a button, a form, a field.
type Listener = (event: object) => void;
function page(...parts: object[]) {
  const listeners = new Map<string, Listener>();
  const window = {} as Window;
  // Where the page says aloud that a press waits (D-137).
  const said = { textContent: "", getAttribute: (name: string) => (name === "data-words" ? "One moment" : null) };
  const document = { addEventListener: (kind: string, act: Listener) => listeners.set(kind, act), removeEventListener: (kind: string) => listeners.delete(kind), getElementById: (id: string) => (id === EARLY_SAID ? said : null), querySelectorAll: () => parts };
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

  // A page wakes up part after part (D-205): first its frame, and a form when its own script has come.
  describe("while a part of the page still sleeps", () => {
    /** React has taken it over. */
    const taken = <T extends object>(at: T): T => Object.assign(at, { __reactProps$a1: {} });
    const passes = (ms: number) => vi.advanceTimersByTime(ms);

    it("keeps what is typed, until the part knows the field, and gives it back where React emptied it", () => {
      const field = new Field();
      const { window, type } = page(field);
      wake(window);
      pressEarly(window);
      field.held = "0911000901";
      type(field); // between the frame and the form: heard by nobody
      passes(3_000);
      expect(field.said).toEqual([]);
      taken(field);
      field.held = ""; // React shows what it knows: nothing
      passes(200);
      expect(field.said).toEqual([["input", "0911000901"], ["change", "0911000901"]]);
      passes(10_000);
      expect(field.said.length, "once").toBe(2);
    });

    it("keeps the last choice, also of somebody who changed their mind twice", () => {
      const box = (value: string, name = "pay") => ({ nodeName: "INPUT", type: "radio", name, form: null, value, isConnected: true, checked: false, click: vi.fn() });
      const [bank, telebirr, other] = [box("bank"), box("telebirr"), box("yes", "news")];
      const { window, type } = page(bank, telebirr, other);
      const choose = (one: ReturnType<typeof box>) => {
        for (const each of [bank, telebirr]) each.checked = each === one;
        type(one);
      };
      other.checked = true;
      type(other);
      choose(bank);
      choose(telebirr);
      choose(bank);
      wake(window);
      pressEarly(window);
      [bank, telebirr, other].forEach(taken);
      passes(200);
      expect([bank, telebirr, other].map((one) => one.click.mock.calls.length)).toEqual([1, 0, 1]);
    });

    it("keeps the choice of the very moment in which the page takes them over", () => {
      const box = (value: string) => ({ nodeName: "INPUT", type: "radio", name: "address", form: null, value, isConnected: true, checked: false, click: vi.fn() });
      for (const before of [true, false]) {
        const [home, shop, sleeping] = [box("home"), box("shop"), button()];
        const { window, type } = page(home, shop, sleeping);
        // As in a browser: what is pressed here is heard at the top of the page too.
        for (const one of [home, shop]) one.click.mockImplementation(() => { one.checked = true; type(one); });
        if (before) {
          home.checked = true;
          type(home);
        }
        wake(window);
        pressEarly(window);
        [home, shop].forEach(taken);
        home.checked = false;
        shop.checked = true;
        type(shop); // React has marked it, and does not answer yet
        shop.checked = false; // and shows what it knows
        home.checked = true;
        passes(2_000);
        expect([home.click.mock.calls.length, shop.click.mock.calls.length], `${before}`).toEqual([0, 1]);
      }
    });

    it("presses a box once more only where the page took it back: some forms turn it over at each press", () => {
      const [cleared, late, sleeping] = [1, 2, 3].map(() => ({ nodeName: "INPUT", type: "checkbox", name: "shop", form: null, value: "", isConnected: true, checked: true, click: vi.fn() }));
      const { window, type } = page(cleared!, late!, sleeping!);
      cleared!.checked = false;
      type(cleared!); // heard by nobody
      wake(window);
      pressEarly(window);
      [cleared!, late!].forEach(taken);
      late!.checked = false;
      type(late!); // heard by the page
      passes(2_000);
      expect([cleared!.click.mock.calls.length, late!.click.mock.calls.length, late!.checked]).toEqual([1, 0, false]);
      late!.checked = false;
      type(late!);
      late!.checked = true; // it was the very moment: React put it back
      passes(2_000);
      expect(late!.click).toHaveBeenCalledOnce();
    });

    it("lets go in the end, also of a press whose part never wakes", () => {
      const [field, send] = [new Field(), button()];
      const { window, listeners, click, type } = page(field);
      field.held = "Sara";
      type(field);
      click(send);
      // As in a browser: what is said to the field is heard at the top of the page too.
      field.dispatchEvent = () => { type(field); return true; };
      wake(window);
      pressEarly(window);
      passes(130_000);
      expect([send.click.mock.calls.length, send.marks.size, listeners.size, window.markxEarly]).toEqual([1, 0, 0, undefined]);
    });

    it("says nothing old over what the page has heard itself since", () => {
      const { window, type } = page();
      const field = new Field();
      field.held = "09";
      type(field);
      wake(window);
      pressEarly(window);
      taken(field);
      field.held = "0911000901";
      type(field);
      passes(10_000);
      expect([field.held, field.said]).toEqual(["0911000901", []]);
    });

    it("does what was pressed once the part with the button is awake, after what was typed there", () => {
      const [field, send] = [new Field(), button()];
      const { window, click, type } = page(field, send);
      wake(window);
      pressEarly(window);
      field.held = "Sara";
      type(field);
      click(send);
      taken(send);
      passes(2_000);
      expect(send.click).not.toHaveBeenCalled();
      taken(field);
      passes(200);
      expect([field.said.length, send.click.mock.calls.length, send.marks.size]).toEqual([2, 1, 0]);
    });

    it("leaves a press alone that the page hears itself, also the one that woke its part", async () => {
      const wakes = button();
      const { window, click } = page(wakes);
      const acts = new Map<string, Listener>();
      Object.assign(window, { addEventListener: (kind: string, act: Listener) => acts.set(kind, act), removeEventListener: (kind: string) => acts.delete(kind) });
      wake(window);
      const rest = vi.fn(() => import("./early-wake"));
      awake(window, rest);
      const known = taken(button());
      click(known);
      const event = {};
      click(wakes, event);
      expect(wakes.marks.size).toBe(1);
      taken(wakes); // React takes it over in the same moment, and hears it
      Object.assign(window, { event });
      acts.get("click")?.(event);
      await vi.advanceTimersByTimeAsync(10_000);
      expect(rest, "nothing had to be done").not.toHaveBeenCalled();
      expect([known, wakes].map((one) => [one.marks.size, one.click.mock.calls.length])).toEqual([[0, 0], [0, 0]]);
      expect(acts.size, "nothing is left behind").toBe(0);
    });

    it("fetches what does the work only when there is some, and asks again where it did not come", async () => {
      const field = new Field();
      const { window, listeners, type } = page(field);
      const rest = vi.fn(() => import("./early-wake"));
      rest.mockImplementationOnce(() => Promise.reject(new Error("no network")));
      wake(window);
      awake(window, rest);
      await vi.advanceTimersByTimeAsync(3_000);
      expect(rest).not.toHaveBeenCalled();
      field.held = "Sara";
      type(field);
      taken(field);
      await vi.advanceTimersByTimeAsync(5_000);
      expect([rest.mock.calls.length, field.said.map(([kind]) => kind), listeners.size]).toEqual([2, ["input", "change"], 0]);
      const quiet = page(taken(button()));
      awake(quiet.window, rest);
      expect([rest.mock.calls.length, quiet.listeners.size, quiet.window.markxEarly], "a page that is awake listens no more").toEqual([2, 0, undefined]);
    });

    it("turns to the field once more in which somebody stands: some bring their list only then", () => {
      vi.stubGlobal("FocusEvent", class { constructor(readonly type: string) {} });
      const { window, listeners } = page();
      const [field, left] = [new Field(), new Field()];
      for (const one of [left, field]) listeners.get("focusin")?.({ target: one });
      Object.assign(window.document, { activeElement: field });
      wake(window);
      pressEarly(window);
      passes(1_000);
      expect(field.said).toEqual([]);
      taken(field);
      passes(200);
      expect([field.said.map(([kind]) => kind), left.said]).toEqual([["focusin"], []]);
      vi.unstubAllGlobals();
    });
  });

  it("stands at the top of every page, small", () => {
    expect(EARLY_PRESS.length).toBeLessThan(2_500);
    const layout = readFileSync(new URL("../app/[lang]/layout.tsx", import.meta.url), "utf8");
    expect(layout.indexOf("EARLY_PRESS }")).toBeGreaterThan(0);
    expect(layout.indexOf("EARLY_PRESS }")).toBeLessThan(layout.indexOf("{children}"));
  });
});
