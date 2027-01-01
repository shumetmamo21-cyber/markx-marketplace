// The little that every page carries of what its scripts do with what was pressed before they came (D-136).
// The rest, `early-wake.ts`, is fetched only where somebody did type or press something early (D-205).

/** `early`: what it held when somebody typed or chose, whether it was ticked, and whether React knew it. */
export type Field = (HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement) & { early?: [string, boolean, boolean] };
export type Early = { button: HTMLButtonElement | null; fields: Field[]; event: Event | null; turned: HTMLElement | null; heard: (at: object) => boolean; stop: () => void };
declare global {
  interface Window {
    markxEarly?: Early;
  }
}

export const EARLY_SAID = "early-said";

export const sayNoMore = (w: Window) => {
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

/** What the page heard itself needs nobody; but a radio button or a box that is pressed in the very moment in
 * which React takes it over goes back a moment later. */
export const counts = (field: Field) => !field.early?.[2] || /^(radio|checkbox)$/.test(field.type);

/** What a page is used with: as long as one of these sleeps, something can be typed that nobody hears. */
export const partsOf = (w: Window) => [...(w.document?.querySelectorAll?.("main :is(button,input,select,textarea)") ?? [])];

/** How often it looks, and for how long: what sleeps then will not wake any more. */
const LOOK_MS = 100;
const LONGEST_MS = 120_000;

/** The page answers now, its parts one after the other. `rest` fetches what does the work, once there is any. */
export function awake(w: Window, rest: () => Promise<typeof import("./early-wake")>, since?: number) {
  const early = w.markxEarly;
  if (!early) return;
  if (since === undefined) {
    // A part may wake up in the very moment in which it is pressed: then it has heard it.
    const after = (event: Event) => event === early.event && early.button && early.heard(early.button) && wake(w);
    const { stop } = early;
    early.stop = () => (stop(), w.removeEventListener?.("click", after), w.removeEventListener?.("submit", after));
    w.addEventListener?.("click", after);
    w.addEventListener?.("submit", after);
    since = Date.now();
  }
  early.fields = early.fields.filter(counts);
  const again = (ms: number) => void setTimeout(() => awake(w, rest, since), ms);
  if (early.button || early.fields.length || early.turned) rest().then(({ pressEarly }) => pressEarly(w), () => again(Math.min(1_000 + (Date.now() - since) / 4, 30_000)));
  else if (Date.now() - since < LONGEST_MS && !partsOf(w).every(early.heard)) again(LOOK_MS);
  else {
    early.stop();
    delete w.markxEarly;
  }
}
