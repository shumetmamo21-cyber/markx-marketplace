import { priceToSantim } from "./amounts";
import type { components } from "./api/schema";
import { type DigitalKind, isDigitalKind } from "./digital";
import { addisDay } from "./format";
import { goesOf } from "./goes";
import type { Locale } from "./i18n";
import type { ListingValues } from "./listing-draft";
import { NO_SIZES, type Sizes, sizesOf, sizesRequest } from "./sizes";
import { firstSigns, given } from "./words-lang";

type Condition = "new" | "used" | "refurbished" | "open_box";

/** The `listing` part of the multipart form (apps/api/markx/offers/schemas.py,
 * `ListingIn`). It travels as JSON beside the photos, so the API's
 * description has no schema for it to generate a type from. */
export type ListingIn = {
  category_id: string;
  // One language is enough (D-147).
  title_en: string | null;
  title_am: string | null;
  description_en: string | null;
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
  own_town_only: boolean;
  // A digital item (D-115): how the buyer gets it, and the shop's own link
  // for a link listing. A file is sent next, on its own.
  digital_delivery: DigitalKind | null;
  digital_link: string | null;
  // Several sizes or colours (D-209), and the colour that each photo shows.
  differs_in: components["schemas"]["DiffersIn"][];
  choices: components["schemas"]["ChoiceIn"][];
  photo_colours: (string | null)[];
  accepts_banned_list: true;
};

/** Whether a listing that had arrived is the one that stands in the form now: the same words
 * and price (D-147). Then its page says so; else the form holds something else by now. */
export function isAsSent(body: ListingIn, made: Pick<components["schemas"]["SellerListingDetailOut"], "title_en" | "title_am" | "description_en" | "description_am" | "price_santim">): boolean {
  return made.price_santim === body.price_santim
    && made.title_en === (body.title_en ?? body.title_am) && made.title_am === (body.title_am ?? body.title_en)
    && made.description_en === (body.description_en ?? body.description_am) && made.description_am === (body.description_am ?? body.description_en);
}

/** The form for what buyers look for and nobody sells (D-169): only the name, in its language. */
export function startNamed(words: string): ListingValues {
  const title = firstSigns(words.trim(), 100);
  return /[\u1200-\u135a]/.test(title) ? { title_am: title } : { title_en: title };
}

/** The form for "another like this one" (D-147): the same words, category, condition,
 * price, delivery and warranty. Not the photos, the number of pieces, a file or a private
 * link: these are the new product's own. */
export function startLike(listing: Pick<components["schemas"]["SellerListingDetailOut"], "title_en" | "title_am" | "description_en" | "description_am" | "category_id" | "condition" | "handmade" | "price_santim" | "made_to_order_days" | "digital_delivery" | "delivers_by_seller_rider" | "delivers_by_partner_courier" | "offers_shop_collection" | "own_town_only" | "warranty_months" | "differs_in" | "choices">, page: Locale): ListingValues {
  const title = given(listing.title_en, listing.title_am, page);
  const words = given(listing.description_en, listing.description_am, page);
  const on = (value: boolean) => (value ? "on" : "");
  return {
    selling: listing.digital_delivery ? "digital" : "carried",
    ...(listing.digital_delivery ? { digital_kind: listing.digital_delivery } : {}),
    title_en: title.en, title_am: title.am, description_en: words.en, description_am: words.am,
    category_id: listing.category_id, condition: listing.condition, handmade: on(listing.handmade),
    price: String(listing.price_santim / 100),
    // Which sizes, and not how many of them: those are the new product's own.
    ...(listing.choices?.length ? { choices: JSON.stringify(sizesOf(listing, false)) } : {}),
    sold: listing.made_to_order_days === null ? "stock" : "made_to_order",
    ...(listing.made_to_order_days === null ? {} : { days: String(listing.made_to_order_days) }),
    ...(listing.digital_delivery ? {} : {
      collection: on(listing.offers_shop_collection), rider: on(listing.delivers_by_seller_rider), courier: on(listing.delivers_by_partner_courier), own_town_only: on(listing.own_town_only),
      warranty_months: String(listing.warranty_months),
    }),
  };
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
export function listingRequest(form: Fields, sizes: Sizes = NO_SIZES, photoColours: (string | null)[] = []): ListingIn | null {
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
      own_town_only: false,
      digital_delivery: kind,
      digital_link: kind === "link" ? text("digital_link") : null,
    };
  }
  const carried = carriedListing(form, text);
  const several = sizesRequest(sizes, carried.made_to_order_days !== null);
  return sizes.on ? { ...carried, ...several, quantity: 0, photo_colours: sizes.kinds.includes("colour") ? photoColours : [] } : carried;
}

function carriedListing(form: Fields, text: (name: string) => string): ListingIn {
  const madeToOrder = text("sold") === "made_to_order";
  const condition = text("condition") as Condition;
  return {
    category_id: text("category_id"),
    title_en: text("title_en") || null,
    title_am: text("title_am") || null,
    description_en: text("description_en") || null,
    description_am: text("description_am") || null,
    condition: LISTING_CONDITIONS.includes(condition) ? condition : "new",
    handmade: form.get("handmade") === "on",
    price_santim: priceToSantim(text("price")) ?? 0, // nothing: the API refuses it
    quantity: madeToOrder ? 0 : Number(text("quantity") || 0),
    made_to_order_days: madeToOrder ? Number(text("days")) : null,
    warranty_months: Number(text("warranty_months") || 0),
    ...goesOf(form),
    digital_delivery: null,
    digital_link: null,
    differs_in: [],
    choices: [],
    photo_colours: [],
    accepts_banned_list: true,
  };
}

/** The days a shop may give as "ready by" when it confirms an order made to
 * order: from today in Addis Ababa to MADE_TO_ORDER_MAX_DAYS ahead, as the
 * date field's own limits. The API checks the same range. */
export function readyByBounds(now: Date = new Date()): { min: string; max: string } {
  return { min: addisDay(now), max: addisDay(new Date(now.getTime() + MADE_TO_ORDER_MAX_DAYS * 86_400_000)) };
}

/** The days on which goods for another town may arrive (D-180): from today to 30 days ahead. The API
 * checks the same. */
export function arrivalBounds(now: Date = new Date()): { min: string; max: string } {
  return { min: addisDay(now), max: addisDay(new Date(now.getTime() + 30 * 86_400_000)) };
}

export type ListingState = "live" | "hidden" | "ended" | "takenDown";

/** What the shop's own list says about one listing now. */
export function listingState(row: { status: string; offer_status: string; removed_by_staff: boolean; shown_to_buyers: boolean }): ListingState {
  if (row.removed_by_staff) return "takenDown";
  if (row.status !== "approved" || row.offer_status === "removed") return "ended";
  return row.shown_to_buyers ? "live" : "hidden";
}
