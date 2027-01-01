// What the scripts of a page do with what was pressed before they came (D-136): the other half of
// `early-press.ts`, whose first half stands in the page itself and is not sent a second time.

export type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
export type Early = { button: HTMLButtonElement | null; fields: Field[]; event: Event | null; stop: () => void };
declare global {
  interface Window {
    markxEarly?: Early;
  }
}

export const EARLY_SAID = "early-said";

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
