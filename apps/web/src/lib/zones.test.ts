import { describe, expect, it } from "vitest";

import { areasToChoose, zonesWithAreas } from "./zones";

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
  it("carry to a form only what it shows and sends (D-164)", () => {
    const zones = [{ id: "z1", code: "bole", name_am: "ቦሌ", name_en: "Bole", city: "Addis Ababa", position: 0, is_active: true, rates: [{ id: "r1", fee_santim: 15000 }], areas: [area("bole-1"), area("bole-2", false)] }];
    expect(areasToChoose(zones)).toEqual([{ code: "bole", name_am: "ቦሌ", name_en: "Bole", areas: [{ id: "bole-1", name_am: "bole-1", name_en: "bole-1" }] }]);
  });
});
