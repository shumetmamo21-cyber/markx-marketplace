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

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
type Early = { button: HTMLButtonElement | null; fields: Field[]; event: Event | null; stop: () => void };
declare global {
  interface Window {
    markxEarly?: Early;
  }
}

export const EARLY_SAID = "early-said";

/** Runs in the page before anything else: plain, and as old as any phone's browser. */
function keep(w: Window, d: Document) {
  // Telegram opened this page itself (D-202), and nothing says so yet: then once more, as a page for there.
  if ("TelegramWebviewProxy" in w && d.cookie.indexOf("in_tg=") < 0) {
    const secure = w.location.protocol === "https:";
    d.cookie = (secure ? "__Host-" : "markx_") + "in_tg=6.0-; Path=/; SameSite=Lax" + (secure ? "; Secure" : "");
    if (d.cookie.indexOf("in_tg=") >= 0) w.location.reload();
  }
  const early: Early = {
    button: null,
    fields: [],
    event: null,
    stop() {
      d.removeEventListener("click", pressed, true);
      d.removeEventListener("submit", sent, true);
      d.removeEventListener("input", typed, true);
      d.removeEventListener("change", typed, true);
    },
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
    const on = at && at.closest ? at.closest("button,a[href]") : null;
    if (!on) return;
    const button = on as HTMLButtonElement;
    if (on.nodeName === "A") mark(null, event);
    // Not one that opens a panel by itself: a second press would close it again. One
    // that sends a form: when the browser has looked at what was typed.
    else if (!button.hasAttribute("popovertarget") && !(button.type === "submit" && button.form)) mark(button, event);
  }
  function sent(event: Event) {
    const form = event.target as HTMLFormElement;
    if (form.hasAttribute("action") || form.method === "dialog") return;
    event.preventDefault();
    mark(((event as SubmitEvent).submitter as HTMLButtonElement | null) || form.querySelector<HTMLButtonElement>("button[type=submit],button:not([type])"), event);
  }
  function typed(event: Event) {
    const field = event.target as Field;
    if (early.fields.indexOf(field) < 0) early.fields.push(field);
  }
  d.addEventListener("click", pressed, true);
  d.addEventListener("submit", sent, true);
  d.addEventListener("input", typed, true);
  d.addEventListener("change", typed, true);
  w.markxEarly = early;
}

export const EARLY_PRESS = `(${keep.toString()})(window,document)`;

const sayNoMore = (w: Window) => {
  const said = w.document?.getElementById(EARLY_SAID);
  if (said) said.textContent = "";
};

/** The page is awake: from here on it hears everything itself. A press that woke it
 * is heard by it too, so it is not kept as well. */
export function wake(w: Window) {
  const early = w.markxEarly;
  if (!early) return;
  early.stop();
  if (early.button && early.event && w.event === early.event) {
    early.button.removeAttribute("data-early");
    early.button = null;
    sayNoMore(w);
  }
}

/** What a field holds, said to the page as if it were typed or chosen now. */
function say(field: Field) {
  if (!field.isConnected) return;
  if (field.type === "checkbox" || field.type === "radio") {
    const box = field as HTMLInputElement;
    const chosen = box.checked;
    if (field.type === "radio" && !chosen) return; // another one of them is
    // Back to what it was, and pressed: the browser and the page both see a change.
    box.checked = !chosen;
    box.click();
    return;
  }
  if (field.type === "file") return void field.dispatchEvent(new Event("change", { bubbles: true }));
  const { value } = field;
  if (field.nodeName !== "SELECT") {
    // React compares with the last value set through the field itself: emptied there,
    // and filled past it, so that what was typed is news.
    field.value = "";
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value")?.set?.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  field.dispatchEvent(new Event("change", { bubbles: true }));
}

/** The page answers now: what was typed is known, and what was pressed is done, if it
 * is still there. */
export function pressEarly(w: Window) {
  const early = w.markxEarly;
  if (!early) return;
  delete w.markxEarly;
  early.stop();
  early.fields.forEach(say);
  const { button } = early;
  if (!button) return;
  // Once the page has taken in what was typed.
  setTimeout(() => {
    button.removeAttribute("data-early");
    sayNoMore(w);
    if (button.isConnected && !button.disabled) button.click();
  }, 0);
}
