import { DRAFT_KEY } from "./api/browser";

// What a shop typed for a new product stays on its phone until it is published (D-147): a
// cheap phone throws the page away when the camera opens. The words and numbers of the
// form, for one shop, on this phone only; never a photo, a file, the private link of a
// digital product, or the yes to the list of things never sold, which is asked for every
// product.

/** PROVISIONAL P-147-1. */
export const KEPT_HOURS = 24;

/** The fields that are kept: these and no others. */
export const KEPT_FIELDS = [
  "selling", "title_en", "title_am", "description_en", "description_am", "category_id", "condition", "handmade",
  "price", "unit", "sold", "days", "quantity", "digital_kind", "collection", "rider", "courier", "goes", "own_town_only", "warranty_months", "choices",
] as const;
export type ListingValues = Partial<Record<(typeof KEPT_FIELDS)[number], string>>;

/** `key`: the number of the form, which goes with the product. `sent`: it has been sent
 * at least once, so it may be there. */
export type Draft = { at: number; like: string | null; key: string; sent: boolean; values: ListingValues };

function read(now: number): Record<string, Draft> {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "{}");
    if (!kept || typeof kept !== "object") return {};
    return Object.fromEntries(Object.entries(kept as Record<string, Draft>).filter(([, draft]) => draft?.values && draft.key && draft.at <= now && now - draft.at < KEPT_HOURS * 3_600_000));
  } catch {
    return {};
  }
}

function write(drafts: Record<string, Draft>): void {
  try {
    if (Object.keys(drafts).length) localStorage.setItem(DRAFT_KEY, JSON.stringify(drafts));
    else localStorage.removeItem(DRAFT_KEY);
  } catch {
    // a phone that keeps nothing: the form works as before
  }
}

export function keepDraft(seller: string, draft: Omit<Draft, "at">, now = Date.now()): void {
  const kept = read(now);
  // From when it was last typed: a day later nobody comes back to it.
  write({ ...kept, [seller]: { ...draft, at: now } });
}

/** What was typed for this shop. A form that is to begin as a copy of a product (`like`)
 * takes up only what was typed in that same form. */
export function draftOf(seller: string, like: string | null, now = Date.now()): Draft | null {
  const draft = read(now)[seller];
  return draft && (like === null || draft.like === like) ? draft : null;
}

export function dropDraft(seller: string, now = Date.now()): void {
  const kept = read(now);
  delete kept[seller];
  write(kept);
}

/** The product that was sent from the form with this number (`was`) had arrived, and the shop
 * goes to it: its words leave the phone. Other words, written over them by now, are the
 * next product's and stay, under a number of their own; and where the form has another
 * number already, that product may be on its way, so nothing of it is touched. */
export function dropArrived(seller: string, was: { key: string; values: ListingValues }, nextKey: string, now = Date.now()): void {
  const draft = read(now)[seller];
  if (!draft || draft.key !== was.key) return;
  if (KEPT_FIELDS.every((name) => (draft.values[name] ?? "") === (was.values[name] ?? ""))) dropDraft(seller, now);
  else keepDraft(seller, { ...draft, key: nextKey, sent: false }, now);
}

/** Takes away what is older than a day, on any page of the Seller centre. */
export function dropOldDrafts(now = Date.now()): void {
  write(read(now));
}

/** The words and numbers in the form now. A field that is not on the page at this moment
 * (the days, while the product is sold from stock) keeps what it had. */
export function typedIn(form: HTMLFormElement, before: ListingValues): ListingValues {
  const values: ListingValues = { ...before };
  for (const name of KEPT_FIELDS) {
    const field = form.elements.namedItem(name);
    if (!field) continue;
    if (field instanceof HTMLInputElement && field.type === "checkbox") values[name] = field.checked ? "on" : "";
    else values[name] = (field as HTMLInputElement | RadioNodeList).value;
  }
  return values;
}
