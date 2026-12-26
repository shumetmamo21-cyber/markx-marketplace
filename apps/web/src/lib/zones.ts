type Listed = { is_active: boolean };
/** `is_active`: only of a list that did not come through `areasToChoose`. */
export type AreaChoice = { id: string; name_am: string; name_en: string; is_active?: boolean };
export type ZoneChoice = { code: string; name_am: string; name_en: string; areas: AreaChoice[] };

/** The sub-cities an area list shows (D-113): the active ones that have at
 * least one active neighbourhood, each with only its active neighbourhoods.
 * A sub-city with none never appears as an empty heading. The API already
 * leaves such a sub-city out of its public list; this keeps every picker
 * right whatever list it is given. */
export function zonesWithAreas<A extends Listed, Z extends Listed & { areas: A[] }>(zones: readonly Z[]): Z[] {
  return zones
    .filter((zone) => zone.is_active)
    .map((zone) => ({ ...zone, areas: zone.areas.filter((area) => area.is_active) }))
    .filter((zone) => zone.areas.length > 0);
}

/** The same list for a form that asks for an area (D-164), with what it shows and sends and nothing
 * else: the fees and the numbers of the sub-cities were a good part of what the page weighed. */
export function areasToChoose<A extends Listed & AreaChoice, Z extends Listed & Omit<ZoneChoice, "areas"> & { areas: A[] }>(zones: readonly Z[]): ZoneChoice[] {
  return zonesWithAreas(zones).map(({ code, name_am, name_en, areas }) => ({ code, name_am, name_en, areas: areas.map((area) => ({ id: area.id, name_am: area.name_am, name_en: area.name_en })) }));
}

/** The code of the sub-city an address lies in, among those MarkX delivers to
 * now: none when its sub-city or its own neighbourhood has been switched off
 * since the address was saved. */
export function zoneOf(zones: readonly { code: string; areas: readonly { id: string }[] }[], areaId: string | undefined): string | undefined {
  return zones.find((zone) => zone.areas.some((area) => area.id === areaId))?.code;
}
