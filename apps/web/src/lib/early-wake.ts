// What the scripts of a page do with what was typed and pressed before they came (D-136): the other half of
// `early-press.ts`, whose first half stands in the page itself. It is fetched only where there is something
// to do (`early-awake.ts`).

import { counts, type Field, partsOf, sayNoMore } from "./early-awake";

const isChoice = (field: Field) => field.type === "radio" && Boolean(field.name) && Boolean(field.early?.[1]);

/** What a field holds, said to the page as if it were typed or chosen now. */
function say(field: Field) {
  if (!field.isConnected) return;
  if (field.type === "checkbox" || field.type === "radio") {
    const box = field as HTMLInputElement;
    const chosen = field.early?.[1] ?? box.checked;
    if (field.type === "radio" && !chosen) return; // another one of them is
    // The page heard it, and it is as somebody left it: once more would take it back where each press turns it over.
    if (field.early?.[2] && box.checked === chosen) return;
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
    early.fields = early.fields.filter((one, at, all) => counts(one) && !(isChoice(one) && all.slice(at + 1).some((other) => isChoice(other) && other.name === one.name && other.form === one.form)));
    for (const field of [...early.fields]) {
      if (field.isConnected && !answers(field, late)) continue;
      say(field);
      // Only now: what was just said is heard at the top of the page too.
      early.fields = early.fields.filter((one) => one !== field);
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
    if (!late && (early.button || early.turned || early.fields.length || !partsOf(w).every(early.heard))) return void setTimeout(look, LOOK_MS[Date.now() - since < AT_FIRST_MS ? 0 : 1]);
    delete w.markxEarly;
    early.stop();
  };
  look();
}
