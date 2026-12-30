"use client";

import { useEffect, useId, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON, FIELD, LINK } from "@/lib/ui";

import { FoldTitle } from "../Fold";
import { ProblemNotice } from "../Resilience";

type Part = Pick<components["schemas"]["BuyerSellerOrderOut"], "id" | "by_phone">;
export type ByPhoneWords = Pick<Messages, "apiErrors"> & { admin: Pick<Messages["admin"], "phoneTitle" | "phoneLead" | "phoneLeadPickUp" | "phoneWhat" | "phoneReached" | "phoneNumber" | "phonePassword" | "phoneDo" | "phoneDone"> };

/** "The buyer has confirmed by phone" (D-183), in place of a code that the buyer cannot show. `who` and
 * `where`: the name and the place on the order, for the questions; `numbers`: its phone numbers. */
export function ByPhone({ part, who, where, numbers, lang, t }: { part: Part; who: string; where: string; numbers: string[]; lang: Locale; t: ByPhoneWords }) {
  const a = t.admin;
  const id = useId();
  const { busy, act } = useActing();
  const [failed, setFailed] = useState("");
  const said = part.by_phone;
  const written = Boolean(said?.confirmed_at);
  const done = useRef<HTMLParagraphElement>(null);
  const sent = useRef(false);
  // The form is gone after it: whoever goes by keyboard or by ear goes on from here.
  useEffect(() => {
    if (written && sent.current) done.current?.focus();
  }, [written]);
  if (said?.confirmed_at) return <p ref={done} tabIndex={-1} className="border-t border-line pt-3 text-sm font-semibold wrap-anywhere" data-by-phone="done">{fill(a.phoneDone, { name: said.reached ?? "", phone: said.phone ?? "", date: formatDateTime(said.confirmed_at, lang) })}</p>;
  if (!said?.possible) return null;
  const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
  return (
    <details className="border-t border-line pt-3" data-by-phone="open">
      <FoldTitle>{a.phoneTitle}</FoldTitle>
      <div className="space-y-3 text-sm">
        {/* Whoever picks everything up has said no place, and is asked for none (D-187). */}
        <p>{where ? a.phoneLead : a.phoneLeadPickUp}</p>
        <div className="rounded-card border border-line p-3 wrap-anywhere">
          <p className="font-semibold">{who}</p>
          {where ? <p>{where}</p> : null}
          <p className="flex flex-wrap gap-x-4">{numbers.map((number) => <a key={number} href={`tel:${number}`} className={LINK}>{number}</a>)}</p>
        </div>
        <p>{a.phoneWhat}</p>
        <form
          method="post"
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            void act(async () => {
              setFailed("");
              const { error } = await browserApi.POST("/api/v1/admin/orders/seller-orders/{seller_order_id}/confirm-by-phone", {
                params: { path: { seller_order_id: part.id } },
                body: { reached: text(form, "reached"), phone: text(form, "reached_at").replace(/[().\/-]/g, " ").replace(/\s+/g, " ").trim(), password: String(form.get("password") ?? "") },
              });
              if (error) setFailed(errorCode(error));
              sent.current = !error;
              return !error;
            });
          }}
        >
          <label className="block space-y-1"><span className="text-sm font-semibold">{a.phoneReached}</span><input name="reached" required minLength={2} maxLength={120} autoComplete="off" className={FIELD} /></label>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{a.phoneNumber}</span>
            <input name="reached_at" type="tel" inputMode="tel" required pattern="\+?[0-9][0-9 \(\)\.\/\-]{2,24}" maxLength={26} list={id} autoComplete="off" className={FIELD} />
            <datalist id={id}>{numbers.map((number) => <option key={number} value={number} />)}</datalist>
          </label>
          <label className="block space-y-1"><span className="text-sm font-semibold">{a.phonePassword}</span><input name="password" type="password" autoComplete="current-password" required maxLength={256} className={FIELD} /></label>
          <button type="submit" disabled={busy} className={BUTTON}>{a.phoneDo}</button>
          {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
        </form>
      </div>
    </details>
  );
}
