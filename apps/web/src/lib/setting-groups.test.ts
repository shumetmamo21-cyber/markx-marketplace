import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { groupOf, hasGroup, plain, says, SETTING_GROUPS } from "./setting-groups";

// The settings in groups, and the field that finds one by its words (D-192).

const store = readFileSync(join(process.cwd(), "../api/markx/core/settings_store.py"), "utf8");
const KEYS = [...store.matchAll(/SettingSpec\(\s*"([a-z0-9_.]+)"/g)].map(([, key]) => key!);

describe("the groups of the settings", () => {
  it("have a place for every setting that the API knows", () => {
    expect(KEYS.length).toBeGreaterThan(115);
    expect(KEYS.filter((key) => !hasGroup(key))).toEqual([]);
    // None stands empty, and none is so long that it is a page of its own again.
    const sizes = SETTING_GROUPS.map((group) => KEYS.filter((key) => groupOf(key) === group).length);
    expect(Math.min(...sizes)).toBeGreaterThan(0);
    expect(Math.max(...sizes)).toBeLessThan(25);
  });

  it("have a name in both languages", () => {
    for (const t of [en, am]) expect(Object.keys(t.admin.settingGroups).sort()).toEqual([...SETTING_GROUPS].sort());
  });

  it("put the narrower beginning first", () => {
    expect([groupOf("auth.staff_lock_minutes"), groupOf("auth.email_reset_minutes"), groupOf("auth.otp_per_phone_per_hour"), groupOf("auth.password_min_length")]).toEqual(["staffSignIn", "email", "sms", "signIn"]);
    expect([groupOf("notifications.sms_enabled"), groupOf("notifications.failure_alert_min")]).toEqual(["sms", "contact"]);
  });
});

describe("the field that finds a setting", () => {
  const words = plain("billing.due_days Days a shop has to pay a bill. አንድ ሱቅ የሂሳብ መጠየቂያ ለመክፈል ያሉት ቀናት");
  it("takes a word of either language, whole or in part, and the name", () => {
    for (const typed of ["bill", "Pay a", "shop BILL", "የሂሳብ", "መጠየቂያ ሱቅ", "due_days", "billing.due", " days "]) expect(says(words, typed), typed).toBe(true);
    for (const typed of ["bill password", "ይለፍ", "xyz"]) expect(says(words, typed), typed).toBe(false);
  });
  it("takes letters that are spoken alike for each other", () => {
    expect(says(plain("የሠራተኞች ሐሳብ ዓመት ፀሐይ"), "ሰራተኞች ሃሳብ አመት ጸሀይ")).toBe(true);
  });
});
