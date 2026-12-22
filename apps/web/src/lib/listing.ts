import { type DigitalKind, isDigitalKind } from "./digital";
import { addisDay } from "./format";

type Condition = "new" | "used" | "refurbished" | "open_box";

/** The `listing` part of the multipart form (apps/api/markx/offers/schemas.py,
 * `ListingIn`). It travels as JSON beside the photos, so the API's
 * description has no schema for it to generate a type from. */
export type ListingIn = {
  category_id: string;
  title_en: string;
  title_am: string | null;
  description_en: string;
  description_am: string | null;
  condition: Condition;
  handmade: boolean;
  price_santim: number;
  quantity: number;
  made_to_order_days: number | null;
  warranty_months: number;
  delivers_by_seller_rider: boolean;
  delivers_by_partner_courier: boolean;
  offers_shop_collection: boolean;
  // A digital item (D-115): how the buyer gets it, and the shop's own link
  // for a link listing. A file is sent next, on its own.
  digital_delivery: DigitalKind | null;
  digital_link: string | null;
  accepts_banned_list: true;
};

/** The listing that was made although the answer to it never came (D-124): the
 * newest of the shop's with the title and the price that were sent, made since
 * the form was opened (`opened`, by the server's clock). Null when there is
 * none: then it has to be sent again. */
export function alreadyMade(rows: { product_id: string; title: string; price_santim: number; created_at: string }[], sent: Pick<ListingIn, "title_en" | "price_santim">, opened: string): string | null {
  return rows.find((row) => row.title === sent.title_en && row.price_santim === sent.price_santim && new Date(row.created_at) >= new Date(opened))?.product_id ?? null;
}

/** As the API keeps them (apps/api/markx/offers/service.py, orders/models.py). */
export const MADE_TO_ORDER_MAX_DAYS = 90;
export { cleanNote, NOTE_MAX_CHARS } from "./note";
export const LISTING_CONDITIONS: readonly Condition[] = ["new", "used", "refurbished", "open_box"];

type Fields = { get(name: string): FormDataEntryValue | null };

/** The new-listing form as the API takes it (D-114), or null while the shop
 * has not confirmed that it read the list of things never sold. Made to
 * order sends no stock and the days needed; from stock sends the count and
 * no days. A digital item (D-115) is new, has no stock, is never made to
 * order and is never carried; only a link listing sends a link. The API
 * checks every value again. */
export function listingRequest(form: Fields): ListingIn | null {
  const text = (name: string) => String(form.get(name) ?? "").trim();
  if (form.get("banned") !== "on") return null;
  const kind = text("selling") === "digital" ? text("digital_kind") : "";
  if (kind) {
    if (!isDigitalKind(kind)) return null;
    return {
      ...carriedListing(form, text),
      condition: "new",
      quantity: 0,
      made_to_order_days: null,
      warranty_months: 0,
      delivers_by_seller_rider: false,
      delivers_by_partner_courier: false,
      offers_shop_collection: false,
      digital_delivery: kind,
      digital_link: kind === "link" ? text("digital_link") : null,
    };
  }
  return carriedListing(form, text);
}

function carriedListing(form: Fields, text: (name: string) => string): ListingIn {
  const madeToOrder = text("sold") === "made_to_order";
  const condition = text("condition") as Condition;
  return {
    category_id: text("category_id"),
    title_en: text("title_en"),
    title_am: text("title_am") || null,
    description_en: text("description_en"),
    description_am: text("description_am") || null,
    condition: LISTING_CONDITIONS.includes(condition) ? condition : "new",
    handmade: form.get("handmade") === "on",
    price_santim: Math.round(Number(text("price")) * 100),
    quantity: madeToOrder ? 0 : Number(text("quantity") || 0),
    made_to_order_days: madeToOrder ? Number(text("days")) : null,
    warranty_months: Number(text("warranty_months") || 0),
    delivers_by_seller_rider: form.get("rider") === "on",
    delivers_by_partner_courier: form.get("courier") === "on",
    offers_shop_collection: form.get("collection") === "on",
    digital_delivery: null,
    digital_link: null,
    accepts_banned_list: true,
  };
}

/** The days a shop may give as "ready by" when it confirms an order made to
 * order: from today in Addis Ababa to MADE_TO_ORDER_MAX_DAYS ahead, as the
 * date field's own limits. The API checks the same range. */
export function readyByBounds(now: Date = new Date()): { min: string; max: string } {
  return { min: addisDay(now), max: addisDay(new Date(now.getTime() + MADE_TO_ORDER_MAX_DAYS * 86_400_000)) };
}

export type ListingState = "live" | "hidden" | "ended" | "takenDown";

/** What the shop's own list says about one listing now. */
export function listingState(row: { status: string; offer_status: string; removed_by_staff: boolean; shown_to_buyers: boolean }): ListingState {
  if (row.removed_by_staff) return "takenDown";
  if (row.status !== "approved" || row.offer_status === "removed") return "ended";
  return row.shown_to_buyers ? "live" : "hidden";
}
