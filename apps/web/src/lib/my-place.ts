// Where the goods should go: the buyer says it once, and MarkX remembers it in the browser (D-180).
// The cookie holds a place and no address: a town, or a neighbourhood of Addis Ababa, with its names,
// so that no page has to ask what it is called. Whoever has not said it is never asked before they
// have looked around.
import type { Locale } from "./i18n";

export const PLACE_COOKIE = "markx_place";
const A_YEAR = 365 * 24 * 60 * 60;

/** `zone`: what the API works out the delivery with. `area`: what an address is saved with. `typed`: a
 * town that is not on the list, called as the buyer typed it. */
export type MyPlace = { zone: string; area: string; en: string; am: string; typed?: boolean };

const ZONE = /^[a-z][a-z0-9_]{1,59}$/;
const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
/** One line, short, and without the sign that stands between the parts. */
const name = (words: string) => words.replace(/[~\p{C}\s]+/gu, " ").trim().slice(0, 80);

export function writePlace({ zone, area, en, am, typed }: MyPlace): string {
  return [zone, area, name(en), name(am), ...(typed ? ["typed"] : [])].join("~");
}

/** What the browser remembers, or null: anything it does not say as MarkX writes it is nothing. */
export function readPlace(value: string | undefined): MyPlace | null {
  let text = value ?? "";
  try {
    text = decodeURIComponent(text);
  } catch {
    return null;
  }
  const [zone = "", area = "", en = "", am = "", typed] = text.split("~");
  if (!ZONE.test(zone) || !ID.test(area) || !name(en) || !name(am)) return null;
  return { zone, area, en: name(en), am: name(am), ...(typed ? { typed: true } : {}) };
}

/** The place in the page's language. */
export function placeName(place: { en: string; am: string }, lang: Locale): string {
  return lang === "am" ? place.am : place.en;
}

/** The cookie as a header sets it; `null` forgets the place. */
export function placeCookie(place: MyPlace | null, secure: boolean): string {
  const value = place ? encodeURIComponent(writePlace(place)) : "";
  return `${PLACE_COOKIE}=${value}; Path=/; Max-Age=${place ? A_YEAR : 0}; SameSite=Lax${secure ? "; Secure" : ""}`;
}

/** The place of a saved address. */
export function placeOf(address: { zone_code: string; delivery_area_id: string; area_name_en: string; area_name_am: string; place_name?: string | null }): MyPlace {
  return { zone: address.zone_code, area: address.delivery_area_id, en: address.area_name_en, am: address.area_name_am, ...(address.place_name ? { typed: true } : {}) };
}

/** The checkout remembers where the last order went, or is to go. */
export function rememberPlace(place: MyPlace): void {
  document.cookie = placeCookie(place, location.protocol === "https:");
}
