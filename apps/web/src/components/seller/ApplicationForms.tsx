"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { type AskWords } from "@/lib/ask-again";
import { fill, type Messages } from "@/lib/i18n";
import { openOrders, type OpenOrders } from "@/lib/open-orders";
import { tellNextPage } from "@/lib/next-page";
import type { CloseWords, PayoutWords } from "@/lib/shop-form-words";
import { ACCOUNT_FIELDS } from "@/lib/typed-kept";
import { BUTTON, BUTTON_FINAL, FIELD, LINK } from "@/lib/ui";

import { AskAgain, useAskAgain } from "../AskAgain";
import { PageLink } from "../PageLink";
import { MoneyProof, type Proof } from "./MoneyProof";
import { Field, SellerForm, type T, text } from "./SellerForm";
import { useTyped } from "./useTyped";

// The forms on the first page of a shop: the account into which it is paid, sending the
// application, closing the shop.

type Schemas = components["schemas"];

/** `missing`: what is still missing, in words, empty when nothing is; the page
 * has a list with the way to each of them above. The button cannot be pressed
 * until then, and says why beforehand (D-128). The API checks it all the same. */
export function SubmitApplicationForm({ sellerId, missing, waits, t }: { sellerId: string; missing: string; /** Why it has to wait though nothing is missing. */ waits?: string; t: Pick<Messages, "apiErrors"> & { seller: Pick<Messages["seller"], "saved" | "submit" | "submitWaits" | "submitted"> } }) {
  if (missing || waits) {
    return (
      <div className="space-y-2" data-still-missing="">
        <button type="button" disabled aria-describedby="still-missing" className={BUTTON}>{t.seller.submit}</button>
        <p id="still-missing" className="text-sm font-semibold">{missing ? fill(t.seller.submitWaits, { items: missing }) : waits}</p>
      </div>
    );
  }
  return (
    <SellerForm t={t} label={t.seller.submit} done={t.seller.submitted} onSubmit={async () => {
      // Inside Telegram MarkX's answer can come there, if it may write (D-207).
      await window.markxTg?.mayWrite("shop");
      return browserApi.POST("/api/v1/seller/{seller_id}/submit", { params: { path: { seller_id: sellerId } } });
    }}>
      {null}
    </SellerForm>
  );
}

/** Closing is final, and asks once more who does it (D-190): `words` and `signIn`. */
export function CloseShopForm({ lang, sellerId, shop, words, signIn, t }: { lang: string; sellerId: string; shop: string; words: AskWords; signIn: string; t: Pick<Messages, "apiErrors"> & { seller: CloseWords } }) {
  const router = useRouter();
  const ask = useAskAgain();
  const top = useRef<HTMLParagraphElement>(null);
  const [open, setOpen] = useState<OpenOrders | null>(null);
  useEffect(() => {
    // Back from a new sign-in (D-190): the fold in which this stands is open again.
    const fold = top.current?.closest("details");
    if (fold && window.location.hash === `#${fold.id}`) fold.open = true;
  }, []);
  const s = t.seller;
  const orders = `/${lang}/seller/${sellerId}/orders`;
  return (
    <>
    <SellerForm
      t={t}
      label={s.closeSend}
      button={BUTTON_FINAL}
      closed={ask.needs === "sign_in"}
      onSubmit={async () => {
        const answer = await ask.run(() => browserApi.POST("/api/v1/seller/{seller_id}/close", { params: { path: { seller_id: sellerId } } }));
        if (answer?.data) {
          // The page it goes on to says that it is done (D-191): nothing of the shop is left to look at.
          tellNextPage("shop-closed", shop);
          router.push(`/${lang}`);
        }
        setOpen(answer?.error && errorCode(answer.error) === "open_orders_remain" ? openOrders(answer.error) : null);
        return answer;
      }}
    >
      <p ref={top} className="text-sm">{s.closeLead}</p>
      <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="confirm" required className="h-5 w-5" />{s.closeConfirm}</label>
      <AskAgain ask={ask} words={words} back={signIn} />
    </SellerForm>
    {/* Which orders keep it open, and the way to each (D-192). */}
    {open ? (
      <div className="mt-2" data-open-orders="">
        <h3 className="font-semibold">{fill(s.closeOpen, { count: open.count })}</h3>
        <ul className="flex flex-wrap gap-x-4">
          {open.orders.map((one) => <li key={one.id}><PageLink href={`${orders}/${one.id}`} className={LINK}>{one.code}</PageLink></li>)}
        </ul>
        {open.count > open.orders.length ? <PageLink href={orders} className={LINK}>{s.closeAllOrders}</PageLink> : null}
      </div>
    ) : null}
    </>
  );
}

/** `proof` and `signIn`: what the owner shows before it is changed (D-133). */
/** `onSaved`: where it stands in the box of an application (D-156). */
export function PayoutForm({ sellerId, proof, signIn, t, kinds, onSaved }: { sellerId: string; proof: Proof; signIn: string; onSaved?: () => void; t: Pick<Messages, "apiErrors" | "moneyProof"> & { seller: PayoutWords; applying?: T["applying"] }; kinds: Messages["labels"]["payoutKind"] }) {
  const s = t.seller;
  const ask = useAskAgain({ first: proof });
  const typed = useTyped(`${sellerId}:account`, ACCOUNT_FIELDS);
  return (
    <SellerForm
      t={t}
      typed={typed}
      label={s.payoutSave}
      reset
      closed={ask.needs === "sign_in"}
      onSubmit={async (form) => {
        const answer = await ask.run(() => browserApi.PUT("/api/v1/seller/{seller_id}/payout-account", {
          params: { path: { seller_id: sellerId } },
          body: {
            kind: text(form, "kind") as Schemas["PayoutAccountIn"]["kind"],
            provider_name: text(form, "provider_name"),
            account_name: text(form, "account_name"),
            account_number: text(form, "account_number"),
          },
        }));
        if (answer && !answer.error) onSaved?.();
        return answer;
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
      <MoneyProof ask={ask} signIn={signIn} t={t.moneyProof} />
    </SellerForm>
  );
}
