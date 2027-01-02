// What is wrong stands at the field itself, in the language of the page, and the page goes there (D-211). It
// comes with the first thing that is wrong (`api/browser.ts`): whoever makes no mistake never loads it.
//
// It hears two things: a browser that finds a field empty or too short before anything is sent, whose own words
// would be in the language of the browser; and the API's refusal, which names the field (`at_the_field.py`).
import { typedSantim } from "./amounts";
import type { FieldWords } from "./at-the-field-words";

type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
type Refused = { field: string; kind?: string; n?: number };
/** `sent`: what the page had sent, to find a field that the page calls by another name. */
export type FromTheApi = { error: unknown; sent: unknown };
type Said = { kind: string; n?: number | string; text?: string };

/** What the API calls by another name than the form does. */
const ALSO: Record<string, string[]> = {
  recipient_name: ["recipient", "name"], driver_notes: ["notes"], delivery_area_id: ["area", "place"], place_name: ["place", "town"], contact_phone: ["phone"],
  current_password: ["current", "password"], new_password: ["password", "new"], email: ["email", "address"], made_to_order_days: ["days"], comment: ["text", "words"],
};

let words: Promise<FieldWords> | undefined;
const load = () => (words ??= fetch(`/field-words/${document.documentElement.lang.startsWith("en") ? "en" : "am"}.json`).then((answer) => (answer.ok ? (answer.json() as Promise<FieldWords>) : Promise.reject(new Error(String(answer.status))))).catch((why: unknown) => {
  words = undefined;
  throw why;
}));

const controls = (part: ParentNode) => [...part.querySelectorAll<Control>("input:not([type=hidden]), textarea, select")].filter((one) => !one.disabled);
const named = (part: ParentNode, name: string) => controls(part).find((one) => one.name === name || one.dataset.field === name);

/** What was sent under this path: `["listing", "title_en"]`. */
const sentAt = (sent: unknown, path: string[]): unknown => path.reduce<unknown>((part, name) => {
  if (part instanceof FormData) {
    const value = part.get(name);
    try {
      return typeof value === "string" && /^[[{]/.test(value) ? JSON.parse(value) : value;
    } catch {
      return value;
    }
  }
  return part && typeof part === "object" ? (part as Record<string, unknown>)[name] : undefined;
}, sent);

/** The field on the page: by its whole path, where one of several rows is meant (`data-field="prices.1.days"`),
 * by its name, by the name that the form has for it, or by what stands in it. */
export function fieldFor(part: ParentNode, field: string, sent: unknown): Control | undefined {
  const path = field.split(".").filter(Boolean);
  const own = path.filter((one) => !/^\d+$/.test(one));
  const last = own.at(-1);
  if (!last) return undefined;
  const marked = (steps: string[]) => controls(part).find((one) => one.dataset.field === steps.join("."));
  // A form with photos sends its words in one part of it: "listing.choices.2.quantity".
  const exact = marked(path) ?? (path.length > 1 ? marked(path.slice(1)) : undefined);
  if (exact) return exact;
  const plain = last.replace(/_(santim|en|am|id)$/, "");
  for (const name of [last, plain, `${plain}_${document.documentElement.lang}`, ...(ALSO[last] ?? [])]) {
    const found = named(part, name);
    // Of several rows with the same fields the first would be a guess.
    if (found && (own.length === path.length || controls(part).filter((one) => one.name === name || one.dataset.field === name).length === 1)) return found;
  }
  // What a list is about has one place for all of it: "choices.4.words.0" is of "choices".
  for (let steps = path; steps.length; steps = steps.slice(0, -1)) {
    const whole = marked(steps) ?? marked(steps.slice(1));
    if (whole) return whole;
  }
  const value = sentAt(sent, path);
  if (value === undefined || value === null || value === "" || typeof value === "object") return undefined;
  const same = controls(part).filter((one) => one.value.trim() === String(value).trim());
  return same.length === 1 ? same[0] : undefined;
}

/** What the browser itself finds wrong, before anything is sent. */
function ofTheBrowser(control: Control): Said {
  const { validity: v } = control;
  const input = control as HTMLInputElement;
  if (v.customError) return { kind: "other", text: control.validationMessage };
  if (v.valueMissing) return { kind: input.type === "checkbox" ? "tick" : input.type === "radio" || control.tagName === "SELECT" ? "choose" : input.type === "date" ? "day" : "missing" };
  if (v.badInput || v.stepMismatch) return { kind: input.type === "date" ? "day" : "number" };
  if (v.tooShort) return { kind: "too_short", n: input.minLength };
  if (v.tooLong) return { kind: "too_long", n: input.maxLength };
  if (v.rangeUnderflow) return { kind: input.type === "date" ? "day" : "at_least", n: input.min };
  if (v.rangeOverflow) return { kind: input.type === "date" ? "day" : "at_most", n: input.max };
  if (v.typeMismatch) return { kind: input.type === "email" ? "email" : "link" };
  return v.patternMismatch && input.title ? { kind: "other", text: input.title } : { kind: v.patternMismatch && input.type === "url" ? "link" : "other" };
}

let at = 0;
const MARK = "data-said-at-the-field";

/** Nothing of an earlier try stays. */
function clear(part: ParentNode) {
  for (const old of part.querySelectorAll<HTMLElement>(`[${MARK}]`)) {
    const control = document.querySelector(`[aria-describedby~="${old.id}"]`);
    if (control) forget(control as Control, old);
    else old.remove();
  }
}

function forget(control: Control, said: HTMLElement) {
  const left = (control.getAttribute("aria-describedby") ?? "").split(" ").filter((id) => id && id !== said.id).join(" ");
  if (left) control.setAttribute("aria-describedby", left);
  else control.removeAttribute("aria-describedby");
  control.removeAttribute("aria-invalid");
  said.remove();
}

/** The words below a field that is gone meanwhile are of no field any more: another answer to a question took
 * it away. It looks only while words stand there. */
let looks: MutationObserver | undefined;
function goesWithIt() {
  looks ??= new MutationObserver(() => {
    const left = [...document.querySelectorAll<HTMLElement>(`[${MARK}]`)];
    for (const said of left) if (!document.querySelector(`[aria-describedby~="${said.id}"]`)) said.remove();
    if (!left.length) {
      looks?.disconnect();
      looks = undefined;
    }
  });
  looks.observe(document.body, { childList: true, subtree: true });
}

/** `aloud`: nobody goes to the field, because somebody stands in it; so a screen reader is told. */
function put(control: Control, text: string, aloud: boolean) {
  // A price says it itself (`BirrField`), below the field; and so does one that is too high (`DeliveryForm`).
  const its = (control.getAttribute("aria-describedby") ?? "").split(" ").map((id) => id && document.getElementById(id));
  if (its.some((one) => one && one.hasAttribute("data-birr-problem")) || control.parentElement?.querySelector("[data-birr-problem]")) return;
  const said = document.createElement("p");
  said.id = `at-the-field-${(at += 1)}`;
  said.setAttribute(MARK, "");
  if (aloud) said.setAttribute("role", "alert");
  said.className = "text-sm font-semibold text-clay";
  said.textContent = text;
  (control.closest("label") ?? control).after(said);
  control.setAttribute("aria-invalid", "true");
  control.setAttribute("aria-describedby", [control.getAttribute("aria-describedby"), said.id].filter(Boolean).join(" "));
  const radio = (control as HTMLInputElement).type === "radio";
  const wrong = !control.validity.valid;
  // What the API refused of a day or of all sizes together is put right in any field of them.
  const around = control.closest<HTMLElement>("[data-around]");
  const field = control.dataset.field ?? "";
  const together = !wrong && around && (field === around.dataset.around || (/\.\d+$/.test(around.dataset.around ?? "") && field.startsWith(`${around.dataset.around}.`))) ? around : null;
  const mine = new AbortController();
  // Of several to choose from, any of them puts it right.
  const right = ({ target }: Event) => {
    if (target === control || (radio && (target as HTMLInputElement).name === control.name) || together?.contains(target as Node)) goes();
  };
  const goes = () => {
    forget(control, said);
    mine.abort();
  };
  // Heard before the page itself does: a size that is taken out is gone afterwards.
  for (const event of ["input", "change"]) document.addEventListener(event, right, { capture: true, signal: mine.signal });
  // One that takes itself away with the press, such as a size of one's own, tells nobody that it changed.
  if (together) document.addEventListener("click", ({ target }) => {
    if ((target as HTMLInputElement).type === "checkbox" && together.contains(target as Node)) goes();
  }, { capture: true, signal: mine.signal });
  // A button beside it, such as "+" or a price to press, fills it in without a word to anybody.
  if (wrong) document.addEventListener("click", () => setTimeout(() => {
    if (!mine.signal.aborted && control.validity.valid) goes();
  }, 50), { signal: mine.signal });
  goesWithIt();
}

/** The words at each field, and the page goes to the first of them. */
function say(all: [Control, string][]) {
  const inOrder = all.sort(([a], [b]) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  const first = inOrder[0]?.[0];
  inOrder.forEach(([control, text], n) => put(control, text, !n && document.activeElement === control));
  if (first) go(first);
}

function go(control: Control) {
  // One that is folded away is opened first.
  for (let fold = control.closest("details"); fold; fold = fold.parentElement?.closest("details") ?? null) fold.open = true;
  control.focus({ preventScroll: true });
  control.scrollIntoView({ block: "center" });
  // What the form itself says comes a moment later, and can push the field away or lead somewhere else. Whoever
  // moves the page by hand meanwhile is left alone.
  const mine = new AbortController();
  for (const event of ["touchstart", "wheel", "keydown", "pointerdown"]) addEventListener(event, () => mine.abort(), { once: true, passive: true, signal: mine.signal });
  for (const after of [120, 500])
    setTimeout(() => {
      const box = control.getBoundingClientRect();
      if (!mine.signal.aborted && document.activeElement === control && (box.top < 0 || box.bottom > innerHeight)) control.scrollIntoView({ block: "center" });
      if (after === 500) mine.abort();
    }, after);
}

const inWords = ({ kinds, said }: FieldWords, { kind, n, text }: Said, code = "") =>
  text || (kind === "said" ? said[code] : undefined) || (kinds[kind as keyof typeof kinds] ?? kinds.other).replace("{n}", String(n ?? ""));

/** A field of a telephone number or an email address says how one is written, whatever is wrong with it. */
function kindAt(control: Control, { field, kind, n }: Refused): Said {
  const empty = !control.value.trim();
  // A list has its place at a field that may well be empty.
  if (empty && kind !== "said" && kind !== "too_many") return { kind: control.tagName === "SELECT" ? "choose" : "missing" };
  const type = (control as HTMLInputElement).type;
  if (kind !== "said" && (type === "tel" || type === "email")) return { kind: type === "tel" ? "phone" : "email" };
  // The API counts in santim, and people write birr.
  return { kind: kind ?? "other", n: n !== undefined && /_santim$/.test(field) ? (n / 100).toLocaleString("en") : n };
}

let waiting = new Set<Control>();
let onItsWay = false;
/** The browser says it of each field by itself, one right after the other: all are heard, and the page goes to
 * the first of them. */
export async function heard(control: Control): Promise<void> {
  waiting.add(control);
  // One that is pressed again while the words are on their way is heard already.
  if (onItsWay) return;
  onItsWay = true;
  // After a press a browser goes on with what waits between one field and the next: a promise alone is too early.
  await new Promise((go) => setTimeout(go));
  const known = await load().catch((why: unknown) => {
    waiting = new Set();
    throw why;
  }).finally(() => {
    onItsWay = false;
  });
  // On a slow phone something was put right, or sent once more, while the words were on their way.
  const all = [...waiting].filter((one) => one.isConnected && !one.validity.valid);
  waiting = new Set();
  clear(control.form ?? document);
  const groups = new Set<string>();
  // Of several to choose from, one is enough.
  say(all.filter((one) => (one as HTMLInputElement).type !== "radio" || (!groups.has(one.name) && groups.add(one.name))).map((one) => [one, inWords(known, ofTheBrowser(one))]));
}

/** Something else stands in the field than what was sent: on a slow phone it was put right while the words were
 * on their way. They would say of a good answer that it is wrong, and go with the next tap, which would then
 * land beside its button (D-215). */
function putRight(control: Control, sent: unknown): boolean {
  if (typeof sent !== "number" && (typeof sent !== "string" || !sent.trim())) return false;
  const now = control.value.trim();
  const written = control.tagName !== "SELECT" && !["checkbox", "radio", "file"].includes((control as HTMLInputElement).type);
  return written && now !== String(sent).trim() && Number(now) !== Number(sent) && typedSantim(now, { price: true }) !== Number(sent);
}

/** Whether every field that the API named was found. */
export async function refused({ error, sent }: FromTheApi, form: ParentNode): Promise<boolean> {
  const { code, details } = (error as { error?: { code?: string; details?: { fields?: Refused[] } } } | undefined)?.error ?? {};
  if (!details?.fields?.length) return false;
  const known = await load();
  clear(form);
  const found = new Map<Control, string>();
  let all = true;
  for (const one of details.fields) {
    const control = fieldFor(form, one.field, sent) ?? fieldFor(document, one.field, sent);
    if (!control) all = false;
    else if (!putRight(control, sentAt(sent, one.field.split(".").filter(Boolean))) && !found.has(control)) found.set(control, inWords(known, kindAt(control, one), code));
  }
  say([...found]);
  return all;
}
