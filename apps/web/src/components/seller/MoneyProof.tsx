"use client";

import { type ReactNode, useState } from "react";

import { errorCode } from "@/lib/api/browser";
import type { Messages } from "@/lib/i18n";

import { SignOutButton } from "../SignOutButton";

// Where a shop's money goes changes only when its owner has just shown who
// they are (D-133), as connecting Telegram does (D-130): with the account's
// password, or, for an account without one, by signing in again. The API says
// which (`proof_needed` of `GET /me`), and says it again when the page has
// been open for longer than a sign-in counts as recent.

export type Proof = "none" | "password" | "sign_in";

/** What is asked for now, and what an answer of the API says about it. */
export function useMoneyProof(first: Proof): { needs: Proof; learn: (error: unknown) => void } {
  const [needs, setNeeds] = useState(first);
  return {
    needs,
    learn: (error) => {
      if (errorCode(error) === "account_password_required") setNeeds("password");
      if (errorCode(error) === "recent_sign_in_required") setNeeds("sign_in");
    },
  };
}

/** The words around `children`, the form's own field for the password; or the
 * way to sign in again and come back here, in place of the form's button. */
export function MoneyProof({ needs, signIn, t, children }: { needs: Proof; signIn: string; t: Messages["moneyProof"]; children: ReactNode }) {
  if (needs === "none") return null;
  if (needs === "sign_in") {
    return (
      <div className="space-y-2" data-money-proof="sign_in">
        <p className="text-sm">{t.signInLead}</p>
        <SignOutButton label={t.signInAgain} home={signIn} />
      </div>
    );
  }
  return (
    <div className="space-y-2" data-money-proof="password">
      <p id="money-proof" className="text-sm">{t.lead}</p>
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{t.password}</span>
        {children}
      </label>
    </div>
  );
}
