import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { apiErrorText, fill } from "./i18n";
import { listed, safeTeamLink, seenByTheInviter } from "./invited";
import { STAFF_ROLES } from "./staff-roles";
import { BRAND } from "@/lib/brand";

const TOKEN = "a1".repeat(32); // 64 of the characters a link has, and nobody's
const ORIGIN = "https://markx.example";

describe("an invitation to a team (F-37, D-127)", () => {
  it("shows only a link to this site's own invitation page", () => {
    for (const good of [`${ORIGIN}/am/invitation#${TOKEN}`, `${ORIGIN}/en/invitation#${TOKEN}`]) {
      expect(safeTeamLink(good, ORIGIN)).toBe(good);
    }
    expect(safeTeamLink(`http://localhost:3000/en/invitation#${TOKEN}`, "http://localhost:3000")).toBeTruthy();
    for (const bad of [
      `https://evil.example/en/invitation#${TOKEN}`,
      `${ORIGIN}.evil.example/en/invitation#${TOKEN}`,
      `${ORIGIN}@evil.example/en/invitation#${TOKEN}`,
      `${ORIGIN}/en/invitation?#${TOKEN}`,
      `${ORIGIN}/en/sign-in#${TOKEN}`,
      `${ORIGIN}/fr/invitation#${TOKEN}`,
      `${ORIGIN}/en/invitation#${TOKEN}x`,
      `${ORIGIN}/en/invitation#${TOKEN.slice(1)}`,
      `javascript:alert(1)//${ORIGIN}/en/invitation#${TOKEN}`,
      "",
      null,
      undefined,
    ]) {
      expect(safeTeamLink(bad, ORIGIN), String(bad)).toBeNull();
    }
  });

  it("tells the person, before they accept, exactly what whoever invited them will see", () => {
    const sara = { name: "Sara", phone: "+251911000050", email: "sara@example.com" };
    expect(seenByTheInviter(sara, false, en.invited)).toEqual(["your name (Sara)", "your phone number (+251911000050)", "your email address (sara@example.com)"]);
    // Among staff, the last four digits, as the staff list shows.
    expect(seenByTheInviter(sara, true, en.invited)[1]).toBe("the last four digits of your number (0050)");
    // An account without a name gives one; one without a number shows none; an
    // address nobody has confirmed is not shown (the page passes none).
    expect(seenByTheInviter({ name: null, phone: null, email: null }, false, en.invited)).toEqual(["the name you give"]);
    const words = fill(en.invited.sees, { details: listed(seenByTheInviter(sara, false, en.invited), en.invited.and, "en") });
    expect(words).toBe("If you accept, whoever invited you sees your name (Sara), your phone number (+251911000050) and your email address (sara@example.com), and then confirms. Until then nothing is added to your account.");
    const amharic = fill(am.invited.sees, { details: listed(seenByTheInviter(sara, false, am.invited), am.invited.and, "am") });
    expect(amharic).toContain("ስምዎን (Sara)፣ ስልክ ቁጥርዎን (+251911000050) እና የኢሜይል አድራሻዎን (sara@example.com)");
  });

  it("joins one, two and three things as each language does", () => {
    expect(listed(["a"], "{first} and {last}", "en")).toBe("a");
    expect(listed(["a", "b"], "{first} and {last}", "en")).toBe("a and b");
    expect(listed(["a", "b", "c"], "{first} and {last}", "en")).toBe("a, b and c");
    expect(listed([], "{first} and {last}", "en")).toBe("");
  });

  it("has words in both languages for the two pages and every refusal", () => {
    for (const section of ["invite", "invited"] as const) {
      for (const [key, words] of Object.entries(am[section])) {
        expect(words, `${section}.${key}`).toMatch(/[ሀ-፿]|^\{first\} እና \{last\}$/);
        expect(words.replace(/\{\w+\}/g, ""), `${section}.${key}`).not.toMatch(/[A-Za-z]{2,}/);
        const english = (en[section] as Record<string, string>)[key] ?? "";
        expect((words.match(/\{\w+\}/g) ?? []).sort(), `${section}.${key}`).toEqual((english.match(/\{\w+\}/g) ?? []).sort());
      }
    }
    // Every code the invitation code of the API answers with (read from it).
    const codes = new Set<string>();
    for (const file of ["teams/service.py", "sellers/service.py"]) {
      const source = readFileSync(new URL(`../../../api/markx/${file}`, import.meta.url), "utf8");
      const part = file.startsWith("teams") ? source : source.slice(source.indexOf("# -- members --"));
      for (const [, code] of part.matchAll(/(?:NotFound|Conflict|PermissionDenied|ValidationFailed)\(\s*"([a-z_]+)"/g)) if (code) codes.add(code);
    }
    for (const expected of ["invitation_ended", "invitation_over", "invitation_not_yours", "own_invitation", "member_back_over", "seat_limit_reached", "staff_code_invalid"]) expect(codes).toContain(expected);
    for (const code of codes) {
      expect(apiErrorText(en, code), code).not.toBe(en.apiErrors.unknown);
      expect(apiErrorText(am, code), code).toMatch(/[ሀ-፿]/);
      expect(apiErrorText(am, code), code).not.toBe(am.apiErrors.unknown);
    }
  });

  it(`offers ${BRAND}'s staff every role the API knows, and no other`, () => {
    const model = readFileSync(new URL("../../../api/markx/accounts/models.py", import.meta.url), "utf8");
    // The class's own lines, up to the next class.
    const body = model.slice(model.indexOf("class StaffRole(StrEnum):")).split(/\n(?=class )/)[0] ?? "";
    const roles = [...body.matchAll(/= "([a-z_]+)"/g)].map(([, role]) => role);
    expect(roles.length).toBeGreaterThan(0);
    expect([...STAFF_ROLES].sort()).toEqual([...roles].sort());
  });
});
