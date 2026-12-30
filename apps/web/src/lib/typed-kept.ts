import { TYPED_KEY } from "./api/browser";

// What somebody typed while their shop applies stays on their phone until it is sent (D-156):
// the phone rings, the page is closed, the camera pushes the page out of a small phone's
// memory. Only the fields named here are kept, and never an account number or a password.
// Signing out takes it away.

/** PROVISIONAL P-156-4: an owner may have to look for a paper at home first. */
export const KEPT_DAYS = 7;

/** The form in which a shop begins to apply; `store_slug_by`: whether MarkX or the shop wrote its link (D-192). */
export const APPLICATION_FIELDS = ["kind", "legal_name", "trade_name", "tin", "licence_number", "contact_phone", "town", "shop_address", "store_slug", "store_slug_by"] as const;
/** What the owner corrects afterwards. */
export const LEGAL_FIELDS = ["legal_name", "trade_name", "tin", "licence_number", "contact_phone", "town", "shop_address"] as const;
/** The account into which the shop is paid: not its number. */
export const ACCOUNT_FIELDS = ["kind", "provider_name", "account_name"] as const;
/** The day on which a paper ends, in the box of that paper. */
export const END_FIELDS = ["expires_on"] as const;

type Values = Record<string, string>;
type Kept = Record<string, { at: number; values: Values }>;

function read(now: number): Kept {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(TYPED_KEY) ?? "{}");
    if (!kept || typeof kept !== "object" || Array.isArray(kept)) return {};
    return Object.fromEntries(Object.entries(kept as Kept).filter(([, one]) => one?.values && one.at <= now && now - one.at < KEPT_DAYS * 86_400_000));
  } catch {
    return {};
  }
}

function write(kept: Kept): void {
  try {
    if (Object.keys(kept).length) localStorage.setItem(TYPED_KEY, JSON.stringify(kept));
    else localStorage.removeItem(TYPED_KEY);
  } catch {
    // a phone that keeps nothing: the form works as before
  }
}

/** `where`: whose form, and which. */
export function keepTyped(where: string, values: Values, now = Date.now()): void {
  write({ ...read(now), [where]: { at: now, values } });
}

export function typedBefore(where: string, now = Date.now()): Values | null {
  return read(now)[where]?.values ?? null;
}

export function dropTyped(where: string, now = Date.now()): void {
  const kept = read(now);
  delete kept[where];
  write(kept);
}

/** What stands in these fields of a form. */
export function valuesOf(form: HTMLFormElement, fields: readonly string[]): Values {
  const values: Values = {};
  for (const name of fields) {
    const field = form.elements.namedItem(name);
    if (field) values[name] = (field as HTMLInputElement | RadioNodeList).value;
  }
  return values;
}

/** Puts them back. True when something stands there now that did not before. */
export function putBack(form: HTMLFormElement, values: Values, fields: readonly string[]): boolean {
  let changed = false;
  for (const name of fields) {
    const field = form.elements.namedItem(name) as HTMLInputElement | RadioNodeList | null;
    const value = values[name];
    if (!field || value === undefined || field.value === value) continue;
    field.value = value;
    changed = true;
  }
  return changed;
}
