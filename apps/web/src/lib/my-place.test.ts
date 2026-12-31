// The place that a browser remembers (D-180), the search in the list of places, and what follows.
import { describe, expect, it } from "vitest";

import en from "../../messages/en.json";
import am from "../../messages/am.json";
import { goesKept, goesOf } from "./goes";
import { howLong } from "./how-long";
import { type MyPlace, placeCookie, placeName, readPlace, writePlace } from "./my-place";
import { asMine, findPlaces, key } from "./places";
import { BRAND } from "@/lib/brand";

const ID = "0190a000-0000-7000-8000-000000000001";
const HAWASSA: MyPlace = { zone: "hawassa", area: ID, en: "Hawassa", am: "ሐዋሳ" };

describe("the place that a browser remembers", () => {
  it("comes back as it was written, also as a header sends it", () => {
    for (const place of [HAWASSA, { ...HAWASSA, zone: "other_oromia", en: "Shaki so", am: "Shaki so", typed: true }]) {
      expect(readPlace(writePlace(place))).toEqual(place);
      expect(readPlace(encodeURIComponent(writePlace(place)))).toEqual(place);
      expect(readPlace(/^__Host-place=([^;]*);/.exec(placeCookie(place, true))?.[1])).toEqual(place);
    }
    expect(placeName(HAWASSA, "am")).toBe("ሐዋሳ");
  });
  it(`is nothing when it does not say it as ${BRAND} writes it`, () => {
    for (const bad of [undefined, "", "hawassa", "Hawassa~x~a~b", `hawassa~${ID}~~`, `ha wassa~${ID}~a~b`, "%E0%A4%A", `hawassa~${ID.replace("0190", "zzzz")}~a~b`]) expect(readPlace(bad), String(bad)).toBeNull();
  });
  it("holds no sign that ends a cookie or a part, whatever somebody typed", () => {
    const written = placeCookie({ ...HAWASSA, en: "a~b; Path=/x\r\nSet-Cookie: y", am: "x".repeat(300), typed: true }, false);
    expect(written.split("; ").slice(1)).toEqual(["Path=/", `Max-Age=${365 * 86_400}`, "SameSite=Lax"]);
    expect(written).not.toMatch(/[\r\n]/);
    expect(readPlace(/=([^;]*);/.exec(written)?.[1])).toMatchObject({ zone: "hawassa", en: "a b; Path=/x Set-Cookie: y" });
    expect(placeCookie(null, true)).toBe("__Host-place=; Path=/; Max-Age=0; SameSite=Lax; Secure");
  });
});

const place = (zone: string, name_en: string, name_am: string, others = "", town?: string) => ({ zone, area_id: ID, region: "r", name_en, name_am, others, in_en: town ?? null, in_am: town ? "አዲስ አበባ" : null, is_other: false });
const PLACES = [place("bole", "Bole Medhanialem", "ቦሌ መድኃኔዓለም", "", "Addis Ababa"), place("hawassa", "Hawassa", "ሐዋሳ", "Awasa; Awassa"), place("mekelle", "Mekelle", "መቐለ", "Makale"), place("asosa", "Asosa", "አሶሳ"), place("bahir_dar", "Bahir Dar", "ባሕር ዳር")];
const found = (typed: string) => findPlaces(PLACES, typed).map(({ zone }) => zone);

describe("a place found by its name", () => {
  it("is found in both languages, in the ways people write it", () => {
    for (const typed of ["Hawassa", "hawasa", "AWASA", "ሐዋሳ", "ሀዋሳ", "ሃዋሳ", "ኃዋሳ", "haw"]) expect(found(typed), typed).toContain("hawassa");
    for (const typed of ["mekele", "Mekelle", "makale", "መቐለ"]) expect(found(typed), typed).toEqual(["mekelle"]);
    for (const typed of ["ባህር ዳር", "ባሕር", "dar", "bahirdar".slice(0, 5)]) expect(found(typed), typed).toEqual(["bahir_dar"]);
  });
  it("has the neighbourhoods of a town whose name was typed, behind what is called so itself", () => {
    expect(found("addis")).toEqual(["bole"]);
    expect(found("አዲስ")).toEqual(["bole"]);
    expect(found("asosa")).toEqual(["asosa"]);
    expect(found("medhani")).toEqual(["bole"]);
  });
  it("is not looked for before the second letter, nor for signs", () => {
    for (const typed of ["", " ", "h", "..", "~"]) expect(found(typed), typed).toEqual([]);
    expect(found("ሐ")).toEqual(["hawassa"]);
    expect(key("  Debre-Mark'os ")).toBe("debremarkos");
  });
  it("is called as it was typed when it is not on the list", () => {
    expect(asMine(PLACES[1]!)).toEqual(HAWASSA);
    expect(asMine(PLACES[1]!, " Shakiso ")).toEqual({ ...HAWASSA, en: "Shakiso", am: "Shakiso", typed: true });
  });
});

describe("how long a delivery takes", () => {
  it("is said in hours within two days, and in days from then on", () => {
    expect([4, 24, 36, 48, 72, 168, 50].map((hours) => howLong(hours, en))).toEqual(["4 hours", "24 hours", "36 hours", "2 days", "3 days", "7 days", "50 hours"]);
    expect(howLong(72, am)).toBe("3 ቀን");
  });
});

describe("where one product goes", () => {
  const form = (values: Record<string, string>) => ({ get: (name: string) => values[name] ?? null });
  const goes = (rider: boolean, courier: boolean, collection: boolean, here: boolean) => ({ delivers_by_seller_rider: rider, delivers_by_partner_courier: courier, offers_shop_collection: collection, own_town_only: here });
  it("follows the shop, or stays in its town, or at the shop", () => {
    expect(goesOf(form({ goes: "all" }))).toEqual(goes(true, false, false, false));
    expect(goesOf(form({ goes: "here", collection: "on" }))).toEqual(goes(true, false, true, true));
    // What goes nowhere can always be picked up: nobody could have it otherwise.
    expect(goesOf(form({ goes: "nowhere" }))).toEqual(goes(false, false, true, false));
  });
  it(`keeps the two ways of old where ${BRAND}'s prices hold`, () => {
    expect(goesOf(form({ rider: "on", collection: "on" }))).toEqual(goes(true, false, true, false));
    expect(goesOf(form({ courier: "on", own_town_only: "on" }))).toEqual(goes(false, true, false, true));
  });
  it("comes back from a form that the phone kept", () => {
    expect(goesKept({ title_en: "x" })).toBeUndefined();
    expect(goesKept({ goes: "here", collection: "on" })).toEqual(goes(true, false, true, true));
    expect(goesKept({ rider: "", courier: "on", collection: "" })).toEqual(goes(false, true, false, false));
  });
});
