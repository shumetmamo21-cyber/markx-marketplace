"use client";

import { type Ref, useState } from "react";

import type { AddressTexts } from "@/lib/account-words";
import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type Locale } from "@/lib/i18n";
import { refusedNumber } from "@/lib/phone";
import type { Place } from "@/lib/place";
import { BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";
import type { ZoneChoice } from "@/lib/zones";

import { useSay } from "./Notices";
import { PageLink } from "./PageLink";
import { backToThePlace, PlaceNow } from "./PlaceNow";
import { ProblemNotice } from "./Resilience";

type Address = components["schemas"]["AddressOut"];

/** A new saved address (C-08), on the account page and, where `onSaved` takes
 * it, at checkout. `next`: the page it is on, for whoever has to sign in again
 * first. `onClose`: it was opened beside addresses that are there already, and
 * can be closed again. */
export function NewAddress({ lang, t, zones, form, next, onSaved, onClose }: { lang: Locale; t: AddressTexts; zones: ZoneChoice[]; form?: Ref<HTMLFormElement>; next: string; onSaved?: (address: Address) => void; onClose?: () => void }) {
  const c = t.checkout;
  const { busy, act } = useActing({ reads: !onSaved });
  const say = useSay();
  const [failed, setFailed] = useState<{ code: string; text: string } | null>(null);
  const [place, setPlace] = useState<Place | null>(null);
  const [asking, setAsking] = useState(false);
  const [area, setArea] = useState("");
  // Each address that was saved, and each change of the area while the phone was looking: what was
  // asked before is nothing for what stands here now.
  const [round, setRound] = useState(0);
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
        const form = new FormData(element);
        const text = (name: string) => String(form.get(name) ?? "").trim();
        void act(async () => {
          setFailed(null);
          say?.("");
          const { data, error } = await browserApi.POST("/api/v1/me/addresses", {
            body: {
              recipient_name: text("recipient"),
              phone: text("phone"),
              delivery_area_id: text("area"),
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
          setArea("");
          anew();
          if (onSaved) onSaved(data);
          else say?.(c.addressSaved);
          return true;
        });
      }}
    >
      {[
        ["recipient", c.recipient, "text", "name"],
        ["phone", c.phone, "tel", "tel"],
      ].map(([name, label, type, auto]) => (
        <label key={name} className="space-y-1">
          <span className="block text-sm font-semibold">{label}</span>
          <input name={name} type={type} autoComplete={auto} required autoFocus={onClose !== undefined && name === "recipient"} className={FIELD} />
        </label>
      ))}
      <label className="space-y-1">
        <span className="block text-sm font-semibold">{c.area}</span>
        <select
          name="area"
          required
          defaultValue=""
          onChange={(event) => {
            // Another part of the town is not where the point is.
            if (area) setPlace(null);
            if (area && asking) anew();
            setArea(event.target.value);
          }}
          className={FIELD}
        >
          <option value="" disabled>{c.chooseArea}</option>
          {zones.map((zone) => (
            <optgroup key={zone.code} label={lang === "am" ? zone.name_am : zone.name_en}>
              {zone.areas.filter((a) => a.is_active !== false).map((a) => (
                <option key={a.id} value={a.id}>{lang === "am" ? a.name_am : a.name_en}</option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      <label className="space-y-1">
        <span className="block text-sm font-semibold">{c.landmark}</span>
        <input name="landmark" required minLength={3} className={FIELD} />
      </label>
      <PlaceNow key={round} words={t.place} off={busy} place={place} onPlace={setPlace} onAsking={setAsking} />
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
