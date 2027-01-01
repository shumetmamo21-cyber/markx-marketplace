// What is wrong stands at the field itself, in the language of the page, and the page goes there (D-211). It
// comes with the first thing that is wrong (`api/browser.ts`): whoever makes no mistake never loads it.
//
// It hears two things: a browser that finds a field empty or too short before anything is sent, whose own words
// would be in the language of the browser; and the API's refusal, which names the field (`at_the_field.py`).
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

/** The field on the page: by its name, by the name that the form has for it, or by what stands in it. */
export function fieldFor(part: ParentNode, field: string, sent: unknown): Control | undefined {
  const path = field.split(".").filter(Boolean);
  const own = path.filter((one) => !/^\d+$/.test(one));
  const last = own.at(-1);
  if (!last) return undefined;
  const plain = last.replace(/_(santim|en|am|id)$/, "");
  for (const name of [last, plain, `${plain}_${document.documentElement.lang}`, ...(ALSO[last] ?? [])]) {
    const found = named(part, name);
    if (found) return found;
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

function put(control: Control, text: string) {
  // A price says it itself (`BirrField`), below the field.
  if (control.parentElement?.querySelector("[data-birr-problem]")) return;
  const said = document.createElement("p");
  said.id = `at-the-field-${(at += 1)}`;
  said.setAttribute(MARK, "");
  said.className = "text-sm font-semibold text-clay";
  said.textContent = text;
  (control.closest("label") ?? control).after(said);
  control.setAttribute("aria-invalid", "true");
  control.setAttribute("aria-describedby", [control.getAttribute("aria-describedby"), said.id].filter(Boolean).join(" "));
  for (const event of ["input", "change"]) control.addEventListener(event, () => forget(control, said), { once: true });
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
function kindAt(control: Control, { kind, n }: Refused): Said {
  const empty = !control.value.trim();
  if (empty && kind !== "said") return { kind: control.tagName === "SELECT" ? "choose" : "missing" };
  const type = (control as HTMLInputElement).type;
  if (kind !== "said" && (type === "tel" || type === "email")) return { kind: type === "tel" ? "phone" : "email" };
  return { kind: kind ?? "other", n };
}

let waiting: Control[] = [];
/** The browser says it of each field by itself, one right after the other: all are heard, and the page goes to
 * the first of them. */
export async function heard(control: Control): Promise<void> {
  waiting.push(control);
  if (waiting.length > 1) return;
  await Promise.resolve();
  const all = waiting;
  const known = await load().finally(() => {
    waiting = [];
  });
  clear(all[0]?.form ?? document);
  const groups = new Set<string>();
  for (const one of all) {
    // Of several to choose from, one is enough.
    if ((one as HTMLInputElement).type === "radio" && (groups.has(one.name) || !groups.add(one.name))) continue;
    put(one, inWords(known, ofTheBrowser(one)));
  }
  if (all[0]) go(all[0]);
}

/** Whether every field that the API named was found. */
export async function refused({ error, sent }: FromTheApi, form: ParentNode): Promise<boolean> {
  const { code, details } = (error as { error?: { code?: string; details?: { fields?: Refused[] } } } | undefined)?.error ?? {};
  if (!details?.fields?.length) return false;
  const known = await load();
  clear(form);
  let first: Control | undefined;
  let all = true;
  for (const one of details.fields) {
    const control = fieldFor(form, one.field, sent) ?? fieldFor(document, one.field, sent);
    if (!control) {
      all = false;
      continue;
    }
    if (control.getAttribute("aria-invalid") !== "true") put(control, inWords(known, kindAt(control, one), code));
    if (!first || control.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING) first = control;
  }
  if (first) go(first);
  return all;
}
