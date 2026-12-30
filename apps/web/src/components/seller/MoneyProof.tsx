"use client";

import type { Proof } from "@/lib/ask-again";
import type { Messages } from "@/lib/i18n";

import { type Ask, AskAgain } from "../AskAgain";

// Where a shop's money goes changes only when its owner has just shown who
// they are (D-133), as connecting Telegram does (D-130) and every important step
// does since D-190 (`AskAgain`), in words of its own. The page knows beforehand
// whether it is asked (`step_proof_needed` of `GET /me`), and the API says it again when the
// page has been open for longer than a sign-in counts as recent.

export type { Proof };

export function MoneyProof({ ask, signIn, keep, t }: { ask: Ask; signIn: string; keep?: Parameters<typeof AskAgain>[0]["keep"]; t: Messages["moneyProof"] }) {
  return <AskAgain ask={ask} words={{ ...t, go: "" }} back={signIn} keep={keep} name="money-proof" />;
}
