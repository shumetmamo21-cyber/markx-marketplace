"use client";

import { type ComponentProps, useId, useState } from "react";

import { NETWORK_FAILED } from "@/lib/api/browser";
import type { Locale } from "@/lib/i18n";
import { PIN } from "@/lib/icons";
import { type MyPlace, placeName } from "@/lib/my-place";
import { FIELD, LINK } from "@/lib/ui";

import { Icon } from "./Icon";
import type { PlaceFinder, TownWords } from "./PlaceFinder";
import { ProblemNotice } from "./Resilience";
import { useLater } from "./useLater";

/** The search in the list of places, fetched once somebody turns to this field (D-180): most people
 * come with a place that they have said before, and the pages of a checkout are nearly full. Until it
 * is there one can type already, and a form with it is not sent. */
export function Finder(props: ComponentProps<typeof PlaceFinder>) {
  const { later, failed, bring } = useLater(false);
  const [typed, setTyped] = useState("");
  const [going, setGoing] = useState(false);
  const id = useId();
  if (later) return <later.PlaceFinder {...props} typed={typed} going={going} />;
  const w = props.t.town;
  return (
    <div className="space-y-2" data-place-finder="">
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">{props.label ?? w.field}</label>
      <input ref={(field) => field?.setCustomValidity(props.optional ? "" : w.pick)} id={id} type="search" autoComplete="off" required={!props.optional} value={typed} onFocus={() => { setGoing(true); void bring(); }} onBlur={() => setGoing(false)} onChange={(event) => setTyped(event.target.value)} className={FIELD} />
      {failed ? <ProblemNotice code={NETWORK_FAILED} retry={() => void bring()} /> : null}
    </div>
  );
}

/** The place as a field of a form: what was chosen, with the way to another one, or the finder. */
export function PlaceField({ lang, t, value, onChange, label, towns }: { lang: Locale; t: { town: TownWords }; value: MyPlace | null; onChange: (place: MyPlace | null) => void; label?: string; towns?: boolean }) {
  if (!value) return <Finder lang={lang} t={t} label={label} pick={onChange} towns={towns} />;
  return (
    <div className="space-y-1" data-place-chosen={value.zone}>
      <span className="block text-sm font-semibold">{label ?? t.town.field}</span>
      <p className="flex flex-wrap items-center justify-between gap-x-3">
        <span className="inline-flex min-w-0 items-center gap-1 font-semibold wrap-anywhere"><Icon d={PIN} className="h-5 w-5 shrink-0 text-highland" />{placeName(value, lang)}</span>
        <button type="button" onClick={() => onChange(null)} className={LINK}>{t.town.change}</button>
      </p>
    </div>
  );
}
