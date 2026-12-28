"use client";

import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { browserApi } from "@/lib/api/browser";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { PIN } from "@/lib/icons";
import { type MyPlace, placeName, writePlace } from "@/lib/my-place";
import { asMine, findPlaces, liesIn, type Place, type Places } from "@/lib/places";
import { BUTTON_QUIET, CARD, FIELD, LINK } from "@/lib/ui";

import { Icon } from "./Icon";

export type TownWords = Messages["town"];
type Words = { town: TownWords };

/** A row of the list: the name, and where it lies. */
function Row({ place, regions, lang }: { place: Place; regions: Places["regions"]; lang: Locale }) {
  return (
    <>
      <span className="font-semibold">{placeName({ en: place.name_en, am: place.name_am }, lang)}</span>
      <span className="text-sm text-slate">{liesIn(place, regions, lang)}</span>
    </>
  );
}

const ROW = "flex min-h-12 w-full flex-wrap items-center gap-x-2 px-3 py-2 text-left hover:bg-mint";

/** Finds a place by its name, in Amharic or in English (D-180). The list is fetched when somebody
 * opens this field and not before. `pick`: in a form, takes what was chosen; without it every place is
 * a button that sends the reader back to `next` with the place remembered, also without a script.
 * `first`: what the server found already. `towns`: the towns in which a shop can stand, and to which
 * it can send, in place of the places of a buyer; `listed`: only those of the list. */
export function PlaceFinder({ lang, t, pick, next = "", first, typed: begun = "", other: begunOther = false, label, towns = false, listed = false, optional = false }: {
  lang: Locale;
  t: Words;
  pick?: (place: MyPlace) => void;
  next?: string;
  first?: Places;
  typed?: string;
  other?: boolean;
  label?: string;
  towns?: boolean;
  listed?: boolean;
  /** The form around it can be sent without it. */
  optional?: boolean;
}) {
  const w = t.town;
  const id = useId();
  const field = useRef<HTMLInputElement>(null);
  const [list, setList] = useState<Places | null>(first ?? null);
  const [state, setState] = useState<"" | "loading" | "failed">("");
  const [typed, setTyped] = useState(begun);
  const [other, setOther] = useState(begunOther);
  const [to, setTo] = useState("");
  const [name, setName] = useState("");

  const load = async () => {
    if (list || state === "loading") return;
    setState("loading");
    const data = await (towns ? townList() : browserApi.GET("/api/v1/delivery/places", {}).then((answer) => answer.data)).catch(() => undefined);
    setList(data ?? null);
    setState(data ? "" : "failed");
  };
  // On its own page the list is what the page is for.
  const opened = useRef(false);
  useEffect(() => {
    if (pick || opened.current) return;
    opened.current = true;
    void load();
  });
  // Something was typed, and nothing is chosen: the form says it at this field, and is not sent.
  useEffect(() => {
    if (pick && !optional) field.current?.setCustomValidity(w.pick);
  }, [pick, optional, w]);

  const places = list?.places ?? [];
  const found = findPlaces(places.filter((place) => !place.is_other), typed);
  const others = places.filter((place) => place.is_other);
  const regions = list?.regions ?? [];
  const nameOf = (region: string) => {
    const one = regions.find(({ code }) => code === region);
    return one ? placeName({ en: one.name_en, am: one.name_am }, lang) : region;
  };
  const enter = (event: KeyboardEvent) => {
    if (event.key !== "Enter") return;
    // The form around it is not sent with this key; on its own page the best answer is taken.
    if (pick) event.preventDefault();
    const [best] = found;
    if (best && pick) pick(asMine(best));
  };
  const action = `/${lang}/deliver-to/set`;
  const elsewhere = others.find((place) => writePlace(asMine(place)) === to);
  const canUse = Boolean(elsewhere) && name.trim().length > 1;

  return (
    <div className="space-y-2" data-place-finder="">
      <Asking page={!pick} lang={lang} next={next} words={w}>
        <label htmlFor={id} className="mb-1 block text-sm font-semibold">{label ?? w.field}</label>
        <input
          ref={field}
          id={id}
          name={pick ? undefined : "q"}
          type="search"
          autoComplete="off"
          required={Boolean(pick) && !optional}
          value={typed}
          onFocus={() => void load()}
          onChange={(event) => {
            setTyped(event.target.value);
            setOther(false);
            void load();
          }}
          onKeyDown={enter}
          aria-describedby={`${id}-hint`}
          className={FIELD}
        />
      </Asking>
      <p id={`${id}-hint`} className="text-sm text-slate">{w.hint}</p>
      <div role="status" className="text-sm">
        {state === "loading" ? w.loading : null}
        {state === "failed" ? w.failed : null}
        {list && typed.trim() && !other ? (found.length ? <span className="sr-only">{fill(w.found, { count: found.length })}</span> : findable(typed) ? w.none : null) : null}
      </div>
      {state === "failed" ? <button type="button" onClick={() => void load()} className={BUTTON_QUIET}>{w.again}</button> : null}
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
      {list && typed.trim() && !other && !listed ? <button type="button" onClick={() => { setOther(true); setName(typed.trim()); }} className={LINK}>{w.notThere}</button> : null}
      {list && other ? (
        <Frame form={!pick} action={action}>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{w.region}</span>
            <select name={pick ? undefined : "to"} required value={to} onChange={(event) => setTo(event.target.value)} className={FIELD}>
              <option value="" disabled>{w.chooseRegion}</option>
              {others.map((place) => <option key={place.zone} value={writePlace(asMine(place))}>{nameOf(place.region)}</option>)}
            </select>
          </label>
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
    </div>
  );
}

/** The towns as the finder reads its places: a town's code stands where a place has its zone. */
async function townList(): Promise<Places | undefined> {
  const { data } = await browserApi.GET("/api/v1/delivery/towns", {});
  return data && { regions: data.regions, places: data.towns.map((town) => ({ ...town, zone: town.code, area_id: town.code, in_am: null, in_en: null })) };
}

const findable = (typed: string) => typed.trim().length > 1;

/** On its own page the field is a form, for a browser without a script: the server looks then. */
function Asking({ page, lang, next, words, children }: { page: boolean; lang: Locale; next: string; words: TownWords; children: ReactNode }) {
  if (!page) return children;
  return (
    <form method="get" action={`/${lang}/deliver-to`} onSubmit={(event) => event.preventDefault()}>
      <input type="hidden" name="next" value={next} />
      {children}
      <noscript><button type="submit" className={`${BUTTON_QUIET} mt-2`}>{words.search}</button></noscript>
    </form>
  );
}

/** On its own page a form; inside another form it cannot be one. */
function Frame({ form, action, children }: { form: boolean; action: string; children: ReactNode }) {
  const look = `${CARD} space-y-3 p-3`;
  return form ? <form method="post" action={action} className={look}>{children}</form> : <div className={look}>{children}</div>;
}

/** The place as a field of a form: what was chosen, with the way to another one, or the finder. */
export function PlaceField({ lang, t, value, onChange, label, towns }: { lang: Locale; t: Words; value: MyPlace | null; onChange: (place: MyPlace | null) => void; label?: string; towns?: boolean }) {
  if (!value) return <PlaceFinder lang={lang} t={t} label={label} pick={onChange} towns={towns} />;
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
