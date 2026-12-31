import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { apiErrorText } from "./i18n";
import { safeInvitationLink } from "./invitation-link";
import { safeTelegramSignInLink } from "./telegram-sign-in";
import { BRAND, BRAND_AM } from "@/lib/brand";

const TOKEN = "A".repeat(43);

describe("a phone number never connects Telegram to an existing account (F-36, D-121)", () => {
  it("says so, in both languages, to someone whose number is already on an account", () => {
    const words = en.auth.telegram.refused_phone_on_other_account;
    expect(words).toContain("a phone number alone never opens an account");
    // The two ways the founder allows, and where to turn otherwise. The
    // first names no button: with F-35's question switched off there is none.
    expect(words).toContain("sign in with that email address and password, then connect Telegram on your account page");
    expect(words).not.toContain(en.auth.telegram.choose_email);
    expect(words).toContain("invitation link");
    expect(words).toContain(`contact ${BRAND} support`);
    const amharic = am.auth.telegram.refused_phone_on_other_account;
    expect(amharic).toMatch(/[ሀ-፿]/);
    expect(amharic).toContain("በዚያ ኢሜይል አድራሻና በይለፍ ቃሉ ይግቡ፤ ከዚያ በመለያ ገጽዎ ቴሌግራምን ያገናኙ");
    expect(amharic).not.toContain(am.auth.telegram.choose_email);
    expect(amharic).toContain("የግብዣ ሊንክ");
    expect(amharic).toContain("ድጋፍ");
    expect(amharic).not.toMatch(/[A-Za-z]{4,}/);
  });

  it("shows only a t.me invitation link to a bot", () => {
    const good = `https://t.me/markx_bot?start=iv-${TOKEN}`;
    expect(safeInvitationLink(good)).toBe(good);
    for (const bad of [
      `http://t.me/markx_bot?start=iv-${TOKEN}`,
      `https://t.me.evil.example/markx_bot?start=iv-${TOKEN}`,
      `https://t.me/markx_bot?start=${TOKEN}`,
      `https://t.me/markx_bot?start=si-${TOKEN}`,
      `javascript:alert(1)//https://t.me/markx_bot?start=iv-${TOKEN}`,
      `https://t.me/markx_bot?start=iv-${TOKEN}&x=1`,
      `https://t.me/markx_bot?start=iv-${TOKEN.slice(1)}`,
      "",
      null,
      undefined,
    ]) {
      expect(safeInvitationLink(bad), String(bad)).toBeNull();
    }
  });

  it("never lets an invitation link pass for a sign-in link, or the other way round", () => {
    expect(safeTelegramSignInLink(`https://t.me/markx_bot?start=iv-${TOKEN}`)).toBeNull();
    expect(safeInvitationLink(`https://t.me/markx_bot?start=si-${TOKEN}`)).toBeNull();
  });

  it("has words in both languages for the button, the link and every refusal", () => {
    for (const key of ["hint", "make", "title", "lead", "expires", "copy", "copied", "copyFailed"] as const) {
      expect(en.invitation[key], key).toBeTruthy();
      expect(am.invitation[key], key).toMatch(/[ሀ-፿]/);
      // No English left in the Amharic, apart from the placeholder's name.
      expect(am.invitation[key].replace(/\{\w+\}/g, ""), key).not.toMatch(/[A-Za-z]{4,}/);
    }
    expect(en.invitation.expires).toContain("{time}");
    expect(am.invitation.expires).toContain("{time}");
    for (const code of ["invitation_not_available", "member_needs_approved_shop", "member_not_found", "staff_not_found", "telegram_sign_in_unavailable", "rate_limited", "permission_denied"]) {
      expect(apiErrorText(en, code), code).not.toBe(en.apiErrors.unknown);
      expect(apiErrorText(am, code), code).not.toBe(am.apiErrors.unknown);
      expect(apiErrorText(am, code), code).toMatch(/[ሀ-፿]/);
    }
  });

  it("tells the shop and the super administrator that a person joins with their own account, never by a number (D-127)", () => {
    for (const lead of [en.invite.shopLead, en.invite.staffLead]) {
      expect(lead).toContain(`accept with their own ${BRAND} account`);
      expect(lead).toMatch(/you confirm\. Until you confirm, they can see and do nothing\.$/);
      expect(lead).not.toMatch(/number/i);
    }
    for (const lead of [am.invite.shopLead, am.invite.staffLead]) {
      expect(lead).toContain(`በራሱ የ${BRAND_AM} መለያ ይቀበላል`);
      expect(lead).toContain("እስኪያረጋግጡ ድረስ ምንም ማየትም ሆነ ማድረግ አይችልም");
      expect(lead).not.toContain("ቁጥር");
    }
  });

  it("warns that a link opens a second account for someone who already has one with an email address", () => {
    // Before D-127 the Team page said how that person kept one account while
    // a number was typed. The new link is opened in the account they have.
    expect(en.invited.signInFirst).toContain("sign in to your own account, or create one");
    expect(am.invited.signInFirst).toContain("በራስዎ መለያ ይግቡ፣ ወይም መለያ ይፍጠሩ");
    // With the link of an account made from a number before, it is still so.
    expect(en.invitation.lead).toContain("this link opens a second, separate one");
    expect(am.invitation.lead).toContain("ሁለተኛ፣ የተለየ መለያ ይከፍታል");
  });

  it("warns, before the button, that a new link ends the one made before", () => {
    expect(en.invitation.hint).toContain("Making a new link ends the one made here before");
    expect(am.invitation.hint).toContain("ከዚህ በፊት እዚህ የተፈጠረው ይቋረጣል");
  });

  it(`says that a shop adds people once ${BRAND} has approved it, never whether a number uses ${BRAND}`, () => {
    expect(en.apiErrors.member_needs_approved_shop).toContain("once it is approved");
    expect(am.apiErrors.member_needs_approved_shop).toContain("ከጸደቀ በኋላ");
    expect(en.apiErrors.member_needs_approved_shop).not.toMatch(/phone|number|sign/i);
    expect(am.apiErrors.member_needs_approved_shop).not.toContain("ቁጥር");
  });
});
