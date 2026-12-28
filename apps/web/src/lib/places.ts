// Finding a place by typing its name, in Amharic or in Latin letters (D-180). Names are written in
// many ways ("Hawassa", "Awasa", "Hawasa"; ሃዋሳ, ሀዋሳ), so what sounds the same counts as the same.
import type { components } from "./api/schema";
import type { Locale } from "./i18n";
import type { MyPlace } from "./my-place";

type Schemas = components["schemas"];
export type Place = Schemas["PlaceOut"];
export type Places = Schemas["PlacesOut"];
type Named = { name_am: string; name_en: string; others?: string; in_am?: string | null; in_en?: string | null };

/** The first letters of rows that sound alike, each with the row that is written most: ሐ ኀ ኸ as ሀ, ሠ
 * as ሰ, ዐ as አ, ፀ as ጸ. Of ሀ and አ the first and the fourth letter sound the same too. */
const SAME_ROW: readonly (readonly [number, number])[] = [[0x1210, 0x1200], [0x1280, 0x1200], [0x12b8, 0x1200], [0x1220, 0x1230], [0x12d0, 0x12a0], [0x1340, 0x1338]];

function plain(sign: string): string {
  const code = sign.codePointAt(0)!;
  const row = SAME_ROW.find(([from]) => code >= from && code < from + 7);
  const as = row ? code - row[0] + row[1] : code;
  return String.fromCodePoint(as === 0x1203 ? 0x1200 : as === 0x12a3 ? 0x12a0 : as);
}

/** A name as it is compared: small letters, no signs between them, nothing doubled. */
export function key(words: string): string {
  return [...words.toLowerCase().normalize("NFKD")]
    .filter((sign) => /[\p{L}\p{N} ]/u.test(sign))
    .map(plain)
    .join("")
    .replace(/(\p{L})\1+/gu, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

const names = (one: Named) => [one.name_en, one.name_am, ...(one.others ?? "").split(";")].map(key).filter(Boolean);

/** How well a place has what was typed: 3 it begins with it, 2 one of its words does, 1 it lies in the
 * town that was typed, 0 not at all. */
function fits(one: Named, typed: string): number {
  const all = names(one);
  if (all.some((name) => name.startsWith(typed))) return 3;
  if (all.some((name) => name.includes(` ${typed}`))) return 2;
  return [one.in_en, one.in_am].some((town) => town && key(town).startsWith(typed)) ? 1 : 0;
}

/** The places that have what was typed, the best first; nothing before the second letter (one is
 * enough in Amharic, where it is a syllable). */
export function findPlaces<P extends Named>(places: readonly P[], typed: string): P[] {
  const words = key(typed);
  if (!words || (words.length < 2 && words.codePointAt(0)! < 0x1200)) return [];
  return places
    .map((place, at) => ({ place, at, fit: fits(place, words) }))
    .filter(({ fit }) => fit)
    .sort((a, b) => b.fit - a.fit || a.at - b.at)
    .map(({ place }) => place);
}

/** What stands under a name in the list: of a neighbourhood its town, of a town its region. */
export function liesIn(place: Place, regions: Places["regions"], lang: Locale): string {
  if (place.in_en) return (lang === "am" ? place.in_am : place.in_en) ?? "";
  const region = regions.find((one) => one.code === place.region);
  return region ? (lang === "am" ? region.name_am : region.name_en) : "";
}

export function asMine(place: Pick<Place, "zone" | "area_id" | "name_en" | "name_am">, typed?: string): MyPlace {
  const own = typed?.trim();
  return { zone: place.zone, area: place.area_id, en: own || place.name_en, am: own || place.name_am, ...(own ? { typed: true } : {}) };
}
