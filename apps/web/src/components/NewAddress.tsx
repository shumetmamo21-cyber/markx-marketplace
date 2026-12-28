"use client";

import { type Ref, useState } from "react";

import type { AddressTexts } from "@/lib/account-words";
import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type Locale } from "@/lib/i18n";
import { refusedNumber } from "@/lib/phone";
import { type MyPlace, placeOf, rememberPlace } from "@/lib/my-place";
import type { Place } from "@/lib/place";
import { BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";

import { useSay } from "./Notices";
import { PageLink } from "./PageLink";
import { PlaceField } from "./PlaceField";
import { backToThePlace, PlaceLate } from "./PlaceLate";
import { ProblemNotice } from "./Resilience";

type Address = components["schemas"]["AddressOut"];

/** A new saved address (C-08), on the account page and, where `onSaved` takes
 * it, at checkout. `next`: the page it is on, for whoever has to sign in again
 * first. `onClose`: it was opened beside addresses that are there already, and
 * can be closed again. `mine`: where the buyer said that goods should go (D-180). */
export function NewAddress({ lang, t, mine, form, next, onSaved, onClose }: { lang: Locale; t: AddressTexts; mine: MyPlace | null; form?: Ref<HTMLFormElement>; next: string; onSaved?: (address: Address) => void; onClose?: () => void }) {
  const c = t.checkout;
  const { busy, act } = useActing({ reads: !onSaved });
  const say = useSay();
  const [failed, setFailed] = useState<{ code: string; text: string } | null>(null);
  const [place, setPlace] = useState<Place | null>(null);
  const [asking, setAsking] = useState(false);
  const [where, setWhere] = useState<MyPlace | null>(mine);
  // Each address that was saved, and each change of the area while the phone was looking: what was
  // asked before is nothing for what stands here now.
  const [round, setRound] = useState(0);
  const [saves, setSaves] = useState(0);
  const anew = () => {
    setAsking(false);
    setRound((n) => n + 1);
  };
  return (
    <form
      ref={form}
      // Never into the address, should it be sent before the scripts have come.
      method="post"
      className="grid gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        // "Review" sends this form too, whatever its own button says.
        if (busy) return;
        const element = event.currentTarget;
        if (asking) return backToThePlace(element);
        if (!where) return;
        const form = new FormData(element);
        const text = (name: string) => String(form.get(name) ?? "").trim();
        void act(async () => {
          setFailed(null);
          say?.("");
          const { data, error } = await browserApi.POST("/api/v1/me/addresses", {
            body: {
              recipient_name: text("recipient"),
              phone: text("phone"),
              phone2: text("phone2") || null,
              delivery_area_id: where.area,
              place_name: where.typed ? where.en : null,
              landmark: text("landmark"),
              driver_notes: text("notes") || null,
              ...place,
            },
          });
          if (error || !data) {
            const code = refusedNumber(errorCode(error), text("phone"));
            setFailed({ code, text: apiErrorText(t, code) });
            // The way back to the one answer that is to be typed again.
            if (code === "phone_invalid") element.querySelector<HTMLInputElement>("[name=phone]")?.focus();
            return false;
          }
          // The same address is not saved twice.
          element.reset();
          setPlace(null);
          setWhere(null);
          setSaves((n) => n + 1);
          anew();
          rememberPlace(placeOf(data));
          if (onSaved) onSaved(data);
          else say?.(c.addressSaved);
          return true;
        });
      }}
    >
      {[
        ["recipient", c.recipient, "text", "name"],
        ["phone", c.phone, "tel", "tel"],
        // For when the first is off (C-08): never needed.
        ["phone2", c.phone2, "tel", "off"],
      ].map(([name, label, type, auto]) => (
        <label key={name} className="space-y-1">
          <span className="block text-sm font-semibold">{label}</span>
          <input name={name} type={type} autoComplete={auto} required={name !== "phone2"} autoFocus={onClose !== undefined && name === "recipient"} aria-describedby={name === "phone2" ? "phone2-hint" : undefined} className={FIELD} />
          {name === "phone2" ? <span id="phone2-hint" className="block text-sm text-slate">{c.phone2Hint}</span> : null}
        </label>
      ))}
      <PlaceField
        key={saves}
        lang={lang}
        t={t}
        value={where}
        label={c.area}
        onChange={(chosen) => {
          // Another part of the town is not where the point is.
          if (where) setPlace(null);
          if (where && asking) anew();
          setWhere(chosen);
        }}
      />
      <label className="space-y-1">
        <span className="block text-sm font-semibold">{c.landmark}</span>
        <input name="landmark" required minLength={3} className={FIELD} />
      </label>
      <PlaceLate key={round} words={t.place} off={busy} place={place} onPlace={setPlace} onAsking={setAsking} />
      <label className="space-y-1">
        <span className="block text-sm font-semibold">{c.notes}</span>
        <input name="notes" className={FIELD} />
      </label>
      {failed ? <ProblemNotice code={failed.code} text={failed.text} retry="submit" busy={busy} className="text-clay" /> : null}
      {failed?.code === "not_authenticated" ? <PageLink href={`/${lang}/sign-in?next=${encodeURIComponent(next)}`} className={BUTTON_QUIET}>{c.signIn}</PageLink> : null}
      <button type="submit" disabled={busy} className={BUTTON}>{c.saveAddress}</button>
      {onClose ? <button type="button" disabled={busy} onClick={onClose} className={BUTTON_QUIET}>{c.useSaved}</button> : null}
    </form>
  );
}
