"use client";

import { useRouter } from "next/navigation";

import { browserApi } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { fill, type Messages } from "@/lib/i18n";
import { ACCOUNT_FIELDS } from "@/lib/typed-kept";
import { BUTTON, BUTTON_FINAL, FIELD } from "@/lib/ui";

import { MoneyProof, type Proof, useMoneyProof } from "./MoneyProof";
import { Field, SellerForm, type T, text } from "./SellerForm";
import { useTyped } from "./useTyped";

// The forms on the first page of a shop: the account into which it is paid, sending the
// application, closing the shop.

type Schemas = components["schemas"];

/** `missing`: what is still missing, in words, empty when nothing is; the page
 * has a list with the way to each of them above. The button cannot be pressed
 * until then, and says why beforehand (D-128). The API checks it all the same. */
export function SubmitApplicationForm({ sellerId, missing, waits, t }: { sellerId: string; missing: string; /** Why it has to wait though nothing is missing. */ waits?: string; t: T }) {
  if (missing || waits) {
    return (
      <div className="space-y-2" data-still-missing="">
        <button type="button" disabled aria-describedby="still-missing" className={BUTTON}>{t.seller.submit}</button>
        <p id="still-missing" className="text-sm font-semibold">{missing ? fill(t.seller.submitWaits, { items: missing }) : waits}</p>
      </div>
    );
  }
  return (
    <SellerForm t={t} label={t.seller.submit} done={t.seller.submitted} onSubmit={() => browserApi.POST("/api/v1/seller/{seller_id}/submit", { params: { path: { seller_id: sellerId } } })}>
      {null}
    </SellerForm>
  );
}

export function CloseShopForm({ lang, sellerId, t }: { lang: string; sellerId: string; t: T }) {
  const router = useRouter();
  const s = t.seller;
  return (
    <SellerForm
      t={t}
      label={s.closeSend}
      button={BUTTON_FINAL}
      onSubmit={async () => {
        const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/close", { params: { path: { seller_id: sellerId } } });
        if (data) router.push(`/${lang}`);
        return { error };
      }}
    >
      <p className="text-sm">{s.closeLead}</p>
      <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="confirm" required className="h-5 w-5" />{s.closeConfirm}</label>
    </SellerForm>
  );
}

/** `proof` and `signIn`: what the owner shows before it is changed (D-133). */
/** `onSaved`: where it stands in the box of an application (D-156). */
export function PayoutForm({ sellerId, proof, signIn, t, kinds, onSaved }: { sellerId: string; proof: Proof; signIn: string; onSaved?: () => void; t: T & Pick<Messages, "moneyProof">; kinds: Messages["labels"]["payoutKind"] }) {
  const s = t.seller;
  const { needs, learn } = useMoneyProof(proof);
  const typed = useTyped(`${sellerId}:account`, ACCOUNT_FIELDS);
  return (
    <SellerForm
      t={t}
      typed={typed}
      label={s.payoutSave}
      reset
      closed={needs === "sign_in"}
      onSubmit={async (form) => {
        const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/payout-account", {
          params: { path: { seller_id: sellerId } },
          body: {
            kind: text(form, "kind") as Schemas["PayoutAccountIn"]["kind"],
            provider_name: text(form, "provider_name"),
            account_name: text(form, "account_name"),
            account_number: text(form, "account_number"),
            password: String(form.get("password") ?? "") || null,
          },
        });
        learn(error);
        if (!error) onSaved?.();
        return { error };
      }}
    >
      <Field label={s.payoutKind}>
        <select name="kind" className={FIELD}>
          {(["bank", "wallet"] as const).map((kind) => <option key={kind} value={kind}>{kinds[kind]}</option>)}
        </select>
      </Field>
      <Field label={s.payoutProvider}><input name="provider_name" required maxLength={200} className={FIELD} /></Field>
      <Field label={s.payoutAccountName}><input name="account_name" required maxLength={200} className={FIELD} /></Field>
      <Field label={s.payoutAccountNumber}><input name="account_number" required inputMode="numeric" autoComplete="off" minLength={6} maxLength={40} className={FIELD} /></Field>
      <MoneyProof needs={needs} signIn={signIn} t={t.moneyProof}>
        <input name="password" type="password" autoComplete="current-password" required maxLength={256} aria-describedby="money-proof" className={FIELD} />
      </MoneyProof>
    </SellerForm>
  );
}
