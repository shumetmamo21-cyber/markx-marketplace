"use client";

import { type ReactNode, useEffect, useState } from "react";

import { browserApi } from "@/lib/api/browser";
import { fill, type Locale } from "@/lib/i18n";
import { type MyPlace, placeName, writePlace } from "@/lib/my-place";
import type { FinderWords } from "@/lib/place-words";
import { asMine, findPlaces, liesIn, type Place, type Places } from "@/lib/places";
import { BUTTON_QUIET, CARD, FIELD, LINK } from "@/lib/ui";

import { PlaceInput } from "./PlaceInput";

/** A row of the list: the name, and where it lies. */
function Row({ place, regions, lang }: { place: Place; regions: Places["regions"]; lang: Locale }) {
  return (
    <>
      <span className="font-semibold">{placeName({ en: place.name_en, am: place.name_am }, lang)}</span>
      <span className="text-sm text-slate">{liesIn(place, regions, lang)}</span>
    </>
  );
}

const ADDIS_ABABA = "addis_ababa";
const ROW = "flex min-h-12 w-full flex-wrap items-center gap-x-2 px-3 py-2 text-left hover:bg-mint";

/** What stands under the field in which a place is typed (D-180): the places that begin with it, in
 * Amharic or in English. The list is fetched when this comes, and not before. `pick`: in a form,
 * takes what was chosen; without it every place is a button that sends the reader back to `next` with
 * the place remembered, also without a script. `first`: what the server found already. `towns`: the
 * towns in which a shop can stand, and to which it can send, in place of the places of a buyer;
 * `listed`: only those of the list. */
export function PlaceList({ lang, t, typed, pick, next = "", first, other: begunOther = false, towns = false, listed = false }: {
  lang: Locale;
  t: { town: FinderWords };
  typed: string;
  pick?: (place: MyPlace) => void;
  next?: string;
  first?: Places;
  other?: boolean;
  towns?: boolean;
  listed?: boolean;
}) {
  const w = t.town;
  const [list, setList] = useState<Places | null>(first ?? null);
  const [failed, setFailed] = useState(false);
  // What was typed when "It is not there" was pressed: other letters look for a place again.
  const [otherFor, setOtherFor] = useState<string | null>(begunOther ? typed : null);
  const [to, setTo] = useState("");
  const [name, setName] = useState("");
  // Each time it is asked for: when this comes, and with "Try again".
  const [asked, setAsked] = useState(0);
  const has = first !== undefined;
  useEffect(() => {
    if (has) return;
    let here = true;
    void (towns ? townList() : browserApi.GET("/api/v1/delivery/places", {}).then((answer) => answer.data)).catch(() => undefined).then((data) => {
      if (!here) return;
      setList(data ?? null);
      setFailed(!data);
    });
    return () => {
      here = false;
    };
  }, [has, towns, asked]);

  const other = otherFor === typed;
  const places = list?.places ?? [];
  const found = findPlaces(places.filter((place) => !place.is_other), typed);
  // Whoever does not find the own neighbourhood in Addis Ababa takes the nearest on the list: as long as
  // it has any (D-207).
  const inAddis = places.some((place) => place.region === ADDIS_ABABA && !place.is_other);
  const others = places.filter((place) => place.is_other && !(inAddis && place.region === ADDIS_ABABA));
  const regions = list?.regions ?? [];
  const nameOf = (region: string) => {
    const one = regions.find(({ code }) => code === region);
    return one ? placeName({ en: one.name_en, am: one.name_am }, lang) : region;
  };
  const action = `/${lang}/deliver-to/set`;
  const elsewhere = others.find((place) => writePlace(asMine(place)) === to);
  const canUse = Boolean(elsewhere) && name.trim().length > 1;

  return (
    <>
      <div role="status" className="text-sm">
        {!list && !failed ? w.loading : null}
        {failed ? w.failed : null}
        {list && typed.trim() && !other ? (found.length ? <span className="sr-only">{fill(w.found, { count: found.length })}</span> : findable(typed) ? w.none : null) : null}
      </div>
      {failed ? <button type="button" onClick={(event) => { event.currentTarget.closest("[data-place-finder]")?.querySelector("input")?.focus(); setFailed(false); setAsked((n) => n + 1); }} className={BUTTON_QUIET}>{w.again}</button> : null}
      {found.length && !other ? (
        <ul className={`${CARD} max-h-80 divide-y divide-line overflow-y-auto`}>
          {found.map((place) => (
            <li key={place.area_id}>
              {pick ? <button type="button" onClick={() => pick(asMine(place))} className={ROW}><Row place={place} regions={regions} lang={lang} /></button> : (
                <form method="post" action={action}>
                  <input type="hidden" name="to" value={writePlace(asMine(place))} />
                  <input type="hidden" name="next" value={next} />
                  <button type="submit" className={ROW}><Row place={place} regions={regions} lang={lang} /></button>
                </form>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      {list && typed.trim() && !other && !listed ? <button type="button" onClick={() => { setOtherFor(typed); setName(typed.trim()); }} className={LINK}>{w.notThere}</button> : null}
      {list && other ? (
        <Frame form={!pick} action={action}>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{w.region}</span>
            <select name={pick ? undefined : "to"} required autoFocus={!begunOther} value={to} onChange={(event) => setTo(event.target.value)} className={FIELD}>
              <option value="" disabled>{w.chooseRegion}</option>
              {others.map((place) => <option key={place.zone} value={writePlace(asMine(place))}>{nameOf(place.region)}</option>)}
            </select>
          </label>
          {towns || !inAddis ? null : <p className="text-sm text-slate">{w.nearest}</p>}
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{w.name}</span>
            <input name={pick ? undefined : "typed"} required minLength={2} maxLength={80} value={name} onChange={(event) => setName(event.target.value)} className={FIELD} />
          </label>
          {pick ? (
            <button type="button" disabled={!canUse} onClick={() => elsewhere && pick(asMine(elsewhere, name))} className={BUTTON_QUIET}>{w.use}</button>
          ) : (
            <>
              <input type="hidden" name="next" value={next} />
              <button type="submit" className={BUTTON_QUIET}>{w.use}</button>
            </>
          )}
        </Frame>
      ) : null}
    </>
  );
}

/** Finding a place on a page of its own ("Deliver to"): a form, for a browser without a script, where
 * the server looks. */
export function PlaceFinder({ lang, t, next, first, typed: begun, other }: { lang: Locale; t: { town: FinderWords }; next: string; first?: Places; typed: string; other: boolean }) {
  const w = t.town;
  const [typed, setTyped] = useState(begun);
  return (
    <div className="space-y-2" data-place-finder="">
      <form method="get" action={`/${lang}/deliver-to`} onSubmit={(event) => event.preventDefault()}>
        <input type="hidden" name="next" value={next} />
        <PlaceInput name="q" label={w.field} hint={w.hint} typed={typed} onType={setTyped} />
        <noscript><button type="submit" className={`${BUTTON_QUIET} mt-2`}>{w.search}</button></noscript>
      </form>
      <PlaceList lang={lang} t={t} typed={typed} next={next} first={first} other={other} />
    </div>
  );
}

/** The towns as the finder reads its places: a town's code stands where a place has its zone. */
async function townList(): Promise<Places | undefined> {
  const { data } = await browserApi.GET("/api/v1/delivery/towns", {});
  return data && { regions: data.regions, places: data.towns.map((town) => ({ ...town, zone: town.code, area_id: town.code, in_am: null, in_en: null })) };
}

const findable = (typed: string) => typed.trim().length > 1;

/** On its own page a form; inside another form it cannot be one. */
function Frame({ form, action, children }: { form: boolean; action: string; children: ReactNode }) {
  const look = `${CARD} space-y-3 p-3`;
  return form ? <form method="post" action={action} className={look}>{children}</form> : <div className={look}>{children}</div>;
}
