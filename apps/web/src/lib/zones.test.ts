import { describe, expect, it } from "vitest";

import { zonesWithAreas } from "./zones";

const area = (id: string, is_active = true) => ({ id, is_active, name_am: id, name_en: id, position: 0 });

describe("area lists (D-113)", () => {
  it("never show a sub-city with no neighbourhood as an empty heading", () => {
    const zones = [
      { code: "bole", is_active: true, areas: [area("bole-1"), area("bole-2", false)] },
      { code: "yeka", is_active: true, areas: [] },
      { code: "lideta", is_active: true, areas: [area("lideta-1", false)] },
      { code: "piassa", is_active: false, areas: [area("piassa-1")] },
    ];
    const shown = zonesWithAreas(zones);
    expect(shown.map((zone) => zone.code)).toEqual(["bole"]);
    expect(shown[0]?.areas.map((a) => a.id)).toEqual(["bole-1"]);
  });
});
