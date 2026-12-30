import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { apiErrorText } from "./i18n";
import { staffAccountWords, TEAM_ERRORS, teamErrors, teamListWords } from "./team-words";

// D-127: the two team pages and the page of an invitation send only their own
// words. A refusal that is missing from the list would read "Something went
// wrong", so the list is held to the API's own code, as the account's is.

const read = (path: string) => readFileSync(fileURLToPath(new URL(`../../../api/markx/${path}`, import.meta.url)), "utf8");
const part = (source: string, from: string, to?: string) => {
  const start = source.indexOf(from);
  const end = to ? source.indexOf(to, start) : source.length;
  expect(start >= 0 && end > start, `${from} … ${to ?? "the end"}`).toBe(true);
  return source.slice(start, end);
};
const page = (path: string) => readFileSync(fileURLToPath(new URL(`../app/[lang]/${path}`, import.meta.url)), "utf8");

describe("the words the team pages get (D-127)", () => {
  it("are those of every refusal their part of the API can give, and no others", () => {
    const sources = [
      ...["teams/service.py", "teams/router.py", "accounts/deps.py", "accounts/proof.py", "accounts/invitations.py", "core/http.py", "core/ratelimit.py", "core/errors.py", "core/turns/busy.py"].map(read),
      part(read("sellers/service.py"), "# -- members --"),
      part(read("admin/service.py"), "# -- staff accounts (AD-06)", "# -- the dispatch board"),
      // A name is asked of both sides, by the account's own rule.
      part(read("accounts/passwords.py"), "def _clean_name", "def _check_new_password"),
      // The password once more, before somebody is let in (D-190).
      part(read("accounts/passwords.py"), "def refuse_unproved", "def _had_other_sessions"),
      part(read("accounts/passwords.py"), "def prove_current_password", "def change_password"),
      part(read("teams/staff_keys.py"), "def prove_password", "def _open_setup"),
      part(read("accounts/service.py"), "def refuse_locked_staff", "def staff_step_failed"),
    ].join("\n");
    const given = Object.keys(en.apiErrors).filter((code) => sources.includes(`"${code}"`));
    expect(given).toEqual(expect.arrayContaining(["invitation_ended", "seat_limit_reached", "last_super_admin", "rate_limited", "name_required"]));
    // What the browser finds out by itself: no connection, no answer.
    expect([...new Set([...given, "network_unavailable", "server_unavailable", "unknown"])].sort()).toEqual([...TEAM_ERRORS].sort());
  });

  it("read as they do everywhere, in both languages; any other refusal reads as the general line", () => {
    for (const messages of [en, am]) {
      const t = { apiErrors: teamErrors(messages) };
      for (const code of TEAM_ERRORS) expect(apiErrorText(t, code), code).toBe(messages.apiErrors[code]);
      expect(apiErrorText(t, "bill_already_paid")).toBe(messages.apiErrors.unknown);
      expect(Object.values(staffAccountWords(messages.admin)).every((words) => words.trim())).toBe(true);
      expect(Object.values(teamListWords(messages.seller)).every((words) => words.trim())).toBe(true);
    }
  });

  it("are all that the three pages send to the browser: each stays within its weight", () => {
    const weight = (words: object) => new TextEncoder().encode(JSON.stringify(words)).length;
    expect(weight(teamErrors(am))).toBeLessThan(weight(am.apiErrors) * 0.2);
    for (const path of ["(shop)/invitation/page.tsx", "seller/[sellerId]/team/page.tsx", "admin/(desk)/staff/page.tsx"]) {
      expect(page(path), path).toContain("teamErrors(t)");
      expect(page(path), path).not.toMatch(/apiErrors: t\.apiErrors|admin: a\b|admin: t\.admin/);
    }
  });
});
