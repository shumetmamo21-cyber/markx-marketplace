import type { components } from "./api/schema";

type Payment = components["schemas"]["PaymentRecordIn"]["method"];

/** How a digital item reaches its buyer (D-115): a file MarkX keeps, a
 * licence key the shop types for each buyer, or the shop's own link. */
export type DigitalKind = "file" | "key" | "link";

export const DIGITAL_KINDS: readonly DigitalKind[] = ["file", "key", "link"];

/** As the API keeps them (apps/api/markx/offers/digital.py, orders/service.py
 * and orders/digital.py); the API checks every one again. */
export const DIGITAL_FILE_MAX_BYTES = 20_000_000;
export const DIGITAL_KEY_MAX_CHARS = 500;
export const DOWNLOAD_LINK_MINUTES = 10;
const LINK_MAX_CHARS = 500;

/** The file picker's filter for what MarkX keeps (PROVISIONAL P-115-2):
 * photos, PDF documents, EPUB e-books and MP3 music. The API decides from
 * the file's own bytes, never from its name. */
export const DIGITAL_FILE_ACCEPT =
  "image/jpeg,image/png,image/webp,application/pdf,application/epub+zip,audio/mpeg,.jpg,.jpeg,.png,.webp,.pdf,.epub,.mp3";

/** A digital item is paid to the shop before it is released, so never in
 * cash at a door (PROVISIONAL P-115-5). */
export const DIGITAL_PAYMENTS: readonly Payment[] = ["telebirr", "bank_transfer", "ethqr"];

export function isDigitalKind(value: unknown): value is DigitalKind {
  return typeof value === "string" && (DIGITAL_KINDS as readonly string[]).includes(value);
}

/** What the browser can tell at once about a file MarkX will not keep: it
 * is empty or too large. Its type is for the API to judge, from its bytes. */
export function digitalFileProblem(file: { size: number }): "digital_file_empty" | "digital_file_too_large" | null {
  if (file.size <= 0) return "digital_file_empty";
  if (file.size > DIGITAL_FILE_MAX_BYTES) return "digital_file_too_large";
  return null;
}

/** A size as people read it: "850 KB", "1.2 MB" (decimal units, as the
 * 20 MB limit is). */
export function fileSize(bytes: number): string {
  if (bytes < 1_000_000) return `${Math.max(1, Math.round(bytes / 1000))} KB`;
  const megabytes = bytes / 1_000_000;
  return `${megabytes < 10 ? megabytes.toFixed(1) : Math.round(megabytes)} MB`;
}

/** Whether a link may be a shop's download link, as the API first checks
 * it: one `https://` address with a host name, no spaces and no user name
 * or password, up to 500 characters. */
export function looksLikeDownloadLink(text: string): boolean {
  const link = text.trim();
  if (!link || link.length > LINK_MAX_CHARS || /\s/.test(link)) return false;
  try {
    const url = new URL(link);
    return url.protocol === "https:" && url.hostname.includes(".") && !url.username && !url.password;
  } catch {
    return false;
  }
}

type Fields = { get(name: string): FormDataEntryValue | null };
type Line = { id: string; digital_delivery?: string | null };

/** The form field that holds one key line's licence key. */
export function keyField(itemId: string): string {
  return `key-${itemId}`;
}

/** A licence key as the API takes it: one plain line, trimmed, up to 500
 * characters. Null for anything else. */
export function cleanKey(raw: string): string | null {
  const key = raw.trim();
  if (!key || key.length > DIGITAL_KEY_MAX_CHARS) return null;
  // No line breaks or other control characters.
  for (const char of key) {
    const code = char.codePointAt(0) ?? 0;
    if (code < 0x20 || (code >= 0x7f && code <= 0x9f) || code === 0x2028 || code === 0x2029) return null;
  }
  return key;
}

/** The body that records a digital order's payment and releases it: the way
 * the buyer paid (never cash) and each key line's key, by its line. Null
 * while a key is missing or is not one plain line. */
export function releaseRequest(form: Fields, items: readonly Line[]): { method: Payment; digital_keys: Record<string, string> } | null {
  const method = String(form.get("method") ?? "") as Payment;
  if (!DIGITAL_PAYMENTS.includes(method)) return null;
  const digital_keys: Record<string, string> = {};
  for (const item of items) {
    if (item.digital_delivery !== "key") continue;
    const key = cleanKey(String(form.get(keyField(item.id)) ?? ""));
    if (key === null) return null;
    digital_keys[item.id] = key;
  }
  return { method, digital_keys };
}

/** Whether checkout can show its delivery, payment and review steps with
 * the cart it has read. A digital cart can at once: nothing is carried, so
 * it needs no address (which is why the cart is read before one is chosen).
 * Any other cart needs a chosen address and must have been read for that
 * address's zone, so its delivery choices and fees are the zone's own: until
 * then, a quick tap cannot review the order with another zone's choices. */
export function checkoutReady(state: {
  cart: { is_digital?: boolean | null } | null;
  addressId: string;
  zone: string | undefined;
  readForZone: string | undefined;
}): boolean {
  if (!state.cart) return false;
  if (state.cart.is_digital) return true;
  return Boolean(state.addressId) && state.zone !== undefined && state.readForZone === state.zone;
}

/** Where a digital part of an order is, as its buyer sees it: waiting for
 * the shop, waiting for the buyer's payment, released (paid and handed over
 * at once), or ended without it. */
export type DigitalStage = "waiting_shop" | "pay_shop" | "released" | "closed";

const RELEASED = ["delivered", "completed", "disputed"];

export function digitalStage(part: { status: string; paid_at?: string | null }): DigitalStage {
  if (part.status === "placed") return "waiting_shop";
  if (part.status === "confirmed" && !part.paid_at) return "pay_shop";
  if (RELEASED.includes(part.status)) return "released";
  return "closed";
}
