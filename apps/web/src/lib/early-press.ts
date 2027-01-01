// On a slow phone a page is there seconds before its scripts, and until they have
// come a button does nothing: what was pressed was lost, and with it what was typed
// (D-136). `EARLY_PRESS` stands at the top of every page, small and without anything
// to load. It keeps the last button pressed, or the form sent, and marks it, and
// remembers which fields were filled in. Once the page answers, `pressEarly` tells it
// what they hold (React knows only what it has heard itself), and does what was
// pressed. Links, a panel that opens by itself and forms that lead to an
// address (search, filters) need no script and go on as they are. One press, one
// action: pressed twice it is done once, and a link pressed after it takes it back.
// That it waits is also said aloud: the words that `EARLY_SAID` carries become its
// text, which a screen reader reads as soon as something stands there (D-137).
//
// A page does not wake up at once: first its frame, and its form when the form's own script has come (D-205).
// What is typed and pressed in between was heard by nobody. So it listens on, leaves alone what React knows
// already (`heard`), and remembers what a field held, for React empties a field that it did not see being filled.

import type { Early, Field } from "./early-awake";

export { awake, EARLY_SAID, wake } from "./early-awake";
export { pressEarly } from "./early-wake";

/** Runs in the page before anything else: plain, and as old as any phone's browser. */
function keep(w: Window, d: Document) {
  // Telegram opened this page itself (D-202), and nothing says so yet: then once more, as a page for there.
  if ("TelegramWebviewProxy" in w && d.cookie.indexOf("in_tg=") < 0) {
    const secure = w.location.protocol === "https:";
    d.cookie = (secure ? "__Host-" : "markx_") + "in_tg=6.0-; Path=/; SameSite=Lax" + (secure ? "; Secure" : "");
    if (d.cookie.indexOf("in_tg=") >= 0) w.location.reload();
  }
  // React leaves its mark on everything that it has taken over.
  const heard = (at: object) => Object.keys(at).some((key) => /^__reactProps/.test(key));
  const early: Early = {
    heard,
    button: null,
    fields: [],
    event: null,
    turned: null,
    stop: () => all.forEach(([kind, act]) => d.removeEventListener(kind, act, true)),
  };
  function mark(button: HTMLButtonElement | null, event: Event) {
    if (early.button) early.button.removeAttribute("data-early");
    early.button = button;
    early.event = event;
    if (button) button.setAttribute("data-early", "");
    const said = d.getElementById("early-said");
    if (said) said.textContent = button ? said.getAttribute("data-words") : "";
  }
  function pressed(event: Event) {
    const at = event.target as Element | null;
    const on = (at && at.closest ? at.closest("button,a[href]") : null) as HTMLButtonElement | null;
    if (!on) return;
    if (on.nodeName === "A" || heard(on)) mark(null, event);
    // Not one that opens a panel by itself: a second press would close it again. One
    // that sends a form: when the browser has looked at what was typed.
    else if (!on.hasAttribute("popovertarget") && !(on.type === "submit" && on.form)) mark(on, event);
  }
  function sent(event: Event) {
    const form = event.target as HTMLFormElement;
    if (heard(form) || form.hasAttribute("action") || form.method === "dialog") return;
    event.preventDefault();
    mark(((event as SubmitEvent).submitter as HTMLButtonElement | null) || form.querySelector<HTMLButtonElement>("button[type=submit],button:not([type])"), event);
  }
  function typed(event: Event) {
    const field = event.target as Field;
    // The last one stands last: what was changed twice counts as it was left.
    early.fields = early.fields.filter((one) => one !== field);
    // A radio button or a box that is ticked while the page takes it over goes back a moment later: once more, then.
    if (heard(field) && !/o$|x$/.test(field.type)) return;
    field.early = [field.value, (field as HTMLInputElement).checked];
    early.fields.push(field);
  }
  // Some fields bring what they need when somebody turns to them: the list of the towns.
  function turned(event: Event) {
    early.turned = heard(event.target as HTMLElement) ? null : (event.target as HTMLElement);
  }
  const all: [string, (event: Event) => void][] = [["click", pressed], ["submit", sent], ["input", typed], ["change", typed], ["focusin", turned]];
  all.forEach(([kind, act]) => d.addEventListener(kind, act, true));
  w.markxEarly = early;
}

export const EARLY_PRESS = `(${keep.toString()})(window,document)`;
