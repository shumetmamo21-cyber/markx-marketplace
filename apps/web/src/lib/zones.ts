type Listed = { is_active: boolean };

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
