// D-133: before a shop's money goes somewhere else, its owner shows who they are.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { BuyersPayForm } from "./seller/BuyersPayForm";
import type { Proof } from "./seller/MoneyProof";
import { PayoutForm } from "./seller/ApplicationForms";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => undefined, push: () => undefined }) }));

const FORMS = {
  "where buyers pay": (proof: Proof, t: typeof en) => createElement(BuyersPayForm, { sellerId: "s1", kind: "telebirr", proof, signIn: "/en/sign-in?next=x", t }),
  "the payout account": (proof: Proof, t: typeof en) => createElement(PayoutForm, { sellerId: "s1", proof, signIn: "/en/sign-in?next=x", t, kinds: t.labels.payoutKind }),
};

describe.each(Object.entries(FORMS))("%s", (_, form) => {
  const draw = (proof: Proof, t = en) => renderToStaticMarkup(form(proof, t)).replaceAll("&#x27;", "'");
  it("asks nothing after a sign-in of a moment ago", () => {
    expect(draw("none")).not.toContain("data-money-proof");
    expect(draw("none")).toContain('type="submit"');
  });
  it("asks for the password, with the reason, in the form that is sent", () => {
    for (const t of [en, am as typeof en]) {
      const html = draw("password", t);
      expect(html).toMatch(/<form[^>]*method="post"[\s\S]*<input[^>]*name="password"[^>]*type="password"|<form[^>]*method="post"[\s\S]*<input[^>]*type="password"[^>]*name="password"/);
      expect(html).toContain(t.moneyProof.lead);
      expect(html).toContain('type="submit"');
    }
  });
  it("offers to sign in again in place of its own button, to an account without a password", () => {
    for (const t of [en, am as typeof en]) {
      const html = draw("sign_in", t);
      expect(html).toContain(t.moneyProof.signInLead);
      expect(html).toContain(t.moneyProof.signInAgain);
      expect(html).not.toContain('type="submit"');
    }
  });
});
