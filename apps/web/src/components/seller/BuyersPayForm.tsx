"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { BUTTON, FIELD } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { ProblemNotice } from "../Resilience";
import { MoneyProof, type Proof, useMoneyProof } from "./MoneyProof";

type Kind = "telebirr" | "bank";

/** Where buyers pay for a digital item (D-132). What was saved stands above
 * the form, as buyers are shown it; the form starts empty again. `proof` and
 * `signIn`: what the owner shows first (`MoneyProof`, D-133). */
export function BuyersPayForm({ sellerId, kind: before, proof, signIn, t }: { sellerId: string; kind: Kind; proof: Proof; signIn: string; t: Pick<Messages, "digitalPay" | "seller" | "apiErrors" | "moneyProof"> }) {
  const w = t.digitalPay;
  const { busy, act } = useActing();
  const [kind, setKind] = useState<Kind>(before);
  const { needs, learn } = useMoneyProof(proof);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  return (
    <form
      // Never into the address, should it be sent before the scripts have come.
      method="post"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        const element = event.currentTarget;
        const form = new FormData(element);
        const text = (name: string) => String(form.get(name) ?? "").trim();
        void act(async () => {
          setProblem(null);
          setSaved(false);
          const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/buyer-payment-account", {
            params: { path: { seller_id: sellerId } },
            body: { kind, bank_name: kind === "bank" ? text("bank_name") : null, account_name: text("account_name"), account_number: text("account_number"), password: String(form.get("password") ?? "") || null },
          });
          if (error) {
            learn(error);
            setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
          } else {
            setSaved(true);
            element.reset();
          }
          return !error;
        });
      }}
    >
      <fieldset className="space-y-1">
        <legend className="text-sm font-semibold">{w.kind}</legend>
        <div className="flex flex-wrap gap-x-4">
          {(["telebirr", "bank"] as const).map((one) => (
            <label key={one} className="inline-flex min-h-12 items-center gap-2 font-semibold">
              <input type="radio" name="kind" value={one} checked={kind === one} onChange={() => setKind(one)} className="h-5 w-5 accent-highland" />
              {one === "bank" ? w.kind_bank : w.kind_telebirr}
            </label>
          ))}
        </div>
      </fieldset>
      {kind === "bank" ? (
        <label className="block space-y-1"><span className="block text-sm font-semibold">{w.bankName}</span><input name="bank_name" required minLength={2} maxLength={100} className={FIELD} /></label>
      ) : null}
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{kind === "bank" ? w.accountNumber : w.telebirrNumber}</span>
        <input key={kind} name="account_number" required inputMode={kind === "bank" ? "numeric" : "tel"} autoComplete="off" minLength={6} maxLength={40} className={FIELD} />
      </label>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{w.accountName}</span><input name="account_name" required autoComplete="off" minLength={2} maxLength={100} className={FIELD} /></label>
      <MoneyProof needs={needs} signIn={signIn} t={t.moneyProof}>
        <input name="password" type="password" autoComplete="current-password" required maxLength={256} aria-describedby="money-proof" className={FIELD} />
      </MoneyProof>
      {needs === "sign_in" ? null : <button type="submit" disabled={busy} className={BUTTON}>{w.save}</button>}
      {saved ? <DoneLine words={w.saved} /> : null}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
