"use client";

import { useId, useState } from "react";

import { NETWORK_FAILED } from "@/lib/api/browser";
import type { Locale } from "@/lib/i18n";
import { PIN } from "@/lib/icons";
import { type MyPlace, placeName } from "@/lib/my-place";
import type { FinderWords } from "@/lib/place-words";
import { LINK } from "@/lib/ui";

import { Icon } from "./Icon";
import { PlaceInput } from "./PlaceInput";
import { ProblemNotice } from "./Resilience";
import { useLater } from "./useLater";

/** A place to be found in a form (D-180). The list, and what looks in it, come once somebody turns to
 * this field: most people come with a place that they have said before, and the pages of a checkout
 * are nearly full. `optional`: the form around it can be sent without it.
 * `focus`: it comes with a press that asks for it, whose button is gone: the keyboard goes on here. */
export function Finder({ lang, t, label, pick, towns, listed, optional = false, focus = false }: { lang: Locale; t: { town: FinderWords }; label?: string; pick: (place: MyPlace) => void; towns?: boolean; listed?: boolean; optional?: boolean; focus?: boolean }) {
  const { later, failed, bring } = useLater(false);
  const [wanted, setWanted] = useState(false);
  const [typed, setTyped] = useState("");
  const w = t.town;
  const turn = () => {
    setWanted(true);
    void bring();
  };
  return (
    <div className="space-y-2" data-place-finder="">
      <div><PlaceInput label={label ?? w.field} hint={w.hint} typed={typed} onType={setTyped} onTurn={turn} must={optional ? "" : w.pick} required={!optional} focus={focus} /></div>
      {!wanted ? null : later ? <later.PlaceList lang={lang} t={t} typed={typed} pick={pick} towns={towns} listed={listed} /> : failed ? <ProblemNotice code={NETWORK_FAILED} retry={turn} /> : <p role="status" className="text-sm">{w.loading}</p>}
    </div>
  );
}

/** The place as a field of a form: what was chosen, with the way to another one, or the finder. The one
 * takes the place of the other, and the keyboard goes with it. */
export function PlaceField({ lang, t, value, onChange, label, towns }: { lang: Locale; t: { town: FinderWords }; value: MyPlace | null; onChange: (place: MyPlace | null) => void; label?: string; towns?: boolean }) {
  const id = useId();
  const [pressed, setPressed] = useState(false);
  const change = (place: MyPlace | null) => {
    setPressed(true);
    onChange(place);
  };
  if (!value) return <Finder lang={lang} t={t} label={label} pick={change} towns={towns} focus={pressed} />;
  return (
    <div className="space-y-1" data-place-chosen={value.zone}>
      <span className="block text-sm font-semibold">{label ?? t.town.field}</span>
      <p className="flex flex-wrap items-center justify-between gap-x-3">
        <span id={id} className="inline-flex min-w-0 items-center gap-1 font-semibold wrap-anywhere"><Icon d={PIN} className="h-5 w-5 shrink-0 text-highland" />{placeName(value, lang)}</span>
        <button type="button" autoFocus={pressed} aria-describedby={id} onClick={() => change(null)} className={LINK}>{t.town.change}</button>
      </p>
    </div>
  );
}
