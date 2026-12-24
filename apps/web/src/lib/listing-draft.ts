import { DRAFT_KEY } from "./draft-key";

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
  "price", "sold", "days", "quantity", "digital_kind", "collection", "rider", "courier", "warranty_months",
] as const;
export type ListingValues = Partial<Record<(typeof KEPT_FIELDS)[number], string>>;

/** A product that was sent and whose answer never came: enough to find it again. */
export type Sent = { title: string; price_santim: number; opened: string; known?: string[] };
export type Draft = { at: number; like: string | null; values: ListingValues; sent?: Sent };

function read(now: number): Record<string, Draft> {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "{}");
    if (!kept || typeof kept !== "object") return {};
    return Object.fromEntries(Object.entries(kept as Record<string, Draft>).filter(([, draft]) => draft?.values && draft.at <= now && now - draft.at < KEPT_HOURS * 3_600_000));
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

/** Whether the form still holds the product that was sent: its title and its price. */
export function isStill(draft: Draft, sent: Sent): boolean {
  const title = draft.values.title_en?.trim() || draft.values.title_am?.trim();
  return draft.sent?.opened === sent.opened && title === sent.title && Math.round(Number(draft.values.price) * 100) === sent.price_santim;
}

export function dropDraft(seller: string, now = Date.now()): void {
  const kept = read(now);
  delete kept[seller];
  write(kept);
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
