// What the API says of a shop in Addis Ababa that has said nothing about its deliveries (D-180), for
// the tests that draw a page of it.
import type { components } from "./schema";

type Schemas = components["schemas"];

export const STANDS: Schemas["WhereOut"] = { town_code: "addis_ababa", town_name_en: "Addis Ababa", town_name_am: "አዲስ አበባ", region_name_en: "Addis Ababa", region_name_am: "አዲስ አበባ" };
export const SENDS: Schemas["ShopDeliveryPublicOut"] = { ...STANDS, own_town: "markx", whole_town: true, own: null, other_towns: "none", carrier: null, others: null, prices: [] };
