// What the scripts of a page do with what was pressed before they came (D-136): the other half of
// `early-press.ts`, whose first half stands in the page itself and is not sent a second time.

/** `early`: what it held when somebody typed or chose, and whether it was ticked. */
export type Field = (HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement) & { early?: [string, boolean] };
export type Early = { button: HTMLButtonElement | null; fields: Field[]; event: Event | null; turned: HTMLElement | null; heard: (at: object) => boolean; stop: () => void };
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

/** The frame of the page is awake. A press that woke it, or a part of it, is heard by it too, so it is not
 * kept as well. */
export function wake(w: Window) {
  const early = w.markxEarly;
  if (early?.button && early.event && w.event === early.event) {
    early.button.removeAttribute("data-early");
    early.button = null;
    sayNoMore(w);
  }
}

const isChoice = (field: Field) => field.type === "radio" && Boolean(field.name) && Boolean(field.early?.[1]);

/** What a field holds, said to the page as if it were typed or chosen now. */
function say(field: Field) {
  if (!field.isConnected) return;
  if (field.type === "checkbox" || field.type === "radio") {
    const box = field as HTMLInputElement;
    const chosen = field.early?.[1] ?? box.checked;
    if (field.type === "radio" && !chosen) return; // another one of them is
    // Back to what it was, and pressed: the browser and the page both see a change.
    box.checked = !chosen;
    box.click();
    return;
  }
  if (field.type === "file") return void field.dispatchEvent(new Event("change", { bubbles: true }));
  const value = field.early?.[0] ?? field.value;
  if (field.nodeName !== "SELECT") {
    // React compares with the last value set through the field itself: emptied there,
    // and filled past it, so that what was typed is news.
    field.value = "";
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value")?.set?.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  field.dispatchEvent(new Event("change", { bubbles: true }));
}

/** How often it looks whether the page has taken something over, at first and later, and for how long. */
const LOOK_MS = [30, 300] as const;
const AT_FIRST_MS = 5_000;
const LONGEST_MS = 120_000;

/** The page answers now, its parts one after the other: what was typed into a part is told to it as soon as it
 * has taken the field over, and what was pressed is done then, if it is still there. */
export function pressEarly(w: Window) {
  const early = w.markxEarly;
  if (!early) return;
  // A part may wake up in the very moment in which it is pressed: then it has heard it.
  const after = (event: Event) => event === early.event && early.button && early.heard(early.button) && wake(w);
  w.addEventListener?.("click", after);
  w.addEventListener?.("submit", after);
  // Seen once already: React marks a field a moment before it answers.
  const seen = new Set<object>();
  const answers = (at: object, late: boolean) => late || (early.heard(at) && (seen.has(at) || !seen.add(at)));
  const since = Date.now();
  const look = () => {
    if (w.markxEarly !== early) return;
    const late = Date.now() - since >= LONGEST_MS;
    // The last time: what it says now is no more typed by somebody.
    if (late) early.stop();
    const { turned } = early;
    if (turned && (!turned.isConnected || answers(turned, late))) {
      early.turned = null;
      if (w.document.activeElement === turned) turned.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    }
    // Of several that exclude each other only the last choice was meant.
    early.fields = early.fields.filter((one, at, all) => !(isChoice(one) && all.slice(at + 1).some((other) => isChoice(other) && other.name === one.name && other.form === one.form)));
    for (const field of [...early.fields]) {
      if (field.isConnected && !answers(field, late)) continue;
      early.fields.splice(early.fields.indexOf(field), 1);
      say(field);
    }
    const { button } = early;
    if (button && !early.fields.length && (!button.isConnected || answers(button, late))) {
      early.button = null;
      // Once the page has taken in what was typed.
      setTimeout(() => {
        button.removeAttribute("data-early");
        sayNoMore(w);
        if (button.isConnected && !button.disabled) button.click();
      }, 0);
    }
    const parts = w.document?.querySelectorAll?.("main :is(button,input,select,textarea)") ?? [];
    if (!late && (early.button || early.turned || early.fields.length || ![...parts].every(early.heard))) return void setTimeout(look, LOOK_MS[Date.now() - since < AT_FIRST_MS ? 0 : 1]);
    delete w.markxEarly;
    early.stop();
    w.removeEventListener?.("click", after);
    w.removeEventListener?.("submit", after);
  };
  look();
}
