"use client";

import { type ReactNode, useId, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { santimAsTyped, typedSantim } from "@/lib/amounts";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { placeName } from "@/lib/my-place";
import { formatPrice } from "@/lib/price";
import { BUTTON, BUTTON_QUIET, CARD, CHOICE, FIELD, HEADING, LINK } from "@/lib/ui";
import type { FinderWords } from "@/lib/place-words";

import { BirrField, type BirrWords } from "../BirrField";
import { DoneLine } from "../DoneLine";
import { Finder } from "../PlaceField";
import { ProblemNotice } from "../Resilience";

type Schemas = components["schemas"];
type Said = Schemas["ShopDeliveryOut"];
type Carrier = NonNullable<Said["carrier"]>;
type Terms = { carrier: Carrier; price: string; days: string };
type Row = { region?: string; town?: string; name: string; sends: boolean; price: string; days: string; /** Staff took it off the list. */ offList?: boolean };
type Words = Pick<Messages, "sending" | "apiErrors"> & { town: FinderWords };

const birr = santimAsTyped;
// The field lets nothing pass that cannot be read; and if it did, the API takes no price below nothing.
const santim = (typed: string) => typedSantim(typed, { price: true }) ?? -1;
const terms = (said: Said["own"], carrier: Carrier, days: string): Terms => ({ carrier: said?.carrier ?? carrier, price: said ? birr(said.fee_santim) : "", days: said ? String(said.days) : days });

function Choice({ name, value, chosen, onChoose, children }: { name: string; value: string; chosen: string; onChoose: () => void; children: ReactNode }) {
  return (
    <label className={CHOICE}>
      <input type="radio" name={name} value={value} checked={chosen === value} onChange={onChoose} className="h-5 w-5 shrink-0" />
      <span className="min-w-0">{children}</span>
    </label>
  );
}

/** `most`: the highest price that MarkX allows, in words where this one is above it. `focus`: the
 * place was added just now. `of`: what the API calls it. */
function PriceAndDays({ of, price, days, most, focus = false, onChange, lang, t, words }: { of: string; price: string; days: string; most: number; focus?: boolean; onChange: (now: { price?: string; days?: string }) => void; lang: Locale; t: Messages["sending"]; words: BirrWords }) {
  const id = useId();
  const over = santim(price) > most;
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="min-w-0 flex-1 basis-32 space-y-1">
        <span className="block text-sm font-semibold">{t.price}</span>
        <BirrField words={words} free required autoFocus={focus} aria-invalid={over || undefined} aria-describedby={over ? id : undefined} data-field={`${of}.fee_santim`} value={price} onChange={(event) => onChange({ price: event.target.value })} className={FIELD} />
      </label>
      <label className="min-w-0 flex-1 basis-32 space-y-1">
        <span className="block text-sm font-semibold">{t.days}</span>
        <input type="number" inputMode="numeric" min={1} max={30} step={1} required data-field={`${of}.days`} value={days} onChange={(event) => onChange({ days: event.target.value })} className={FIELD} />
      </label>
      {over ? <p id={id} data-birr-problem="" className="basis-full text-sm font-semibold text-clay">{fill(t.overNow, { price: formatPrice(most, lang) })}</p> : null}
    </div>
  );
}

function WhoCarries({ name, chosen, onChoose, t }: { name: string; chosen: Carrier; onChoose: (carrier: Carrier) => void; t: Messages["sending"] }) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">{t.who}</legend>
      <Choice name={name} value="seller_rider" chosen={chosen} onChoose={() => onChoose("seller_rider")}>{t.rider}</Choice>
      <Choice name={name} value="transport" chosen={chosen} onChoose={() => onChoose("transport")}>{t.transport}</Choice>
    </fieldset>
  );
}

/** Where the shop sends, who carries it, the price and the days (D-180): in its own town, to other
 * towns, and single regions and towns with another price. It is said as one answer; the API checks
 * every value again. */
export function DeliveryForm({ sellerId, said, lang, t }: { sellerId: string; said: Said; lang: Locale; t: Words }) {
  const w = t.sending;
  const { busy, act } = useActing();
  const [own, setOwn] = useState<Said["own_town"]>(said.own_town);
  const [ownTerms, setOwnTerms] = useState(() => terms(said.own, "seller_rider", "1"));
  const [other, setOther] = useState<Said["other_towns"]>(said.other_towns);
  const [others, setOthers] = useState(() => ({ ...terms(said.others, "transport", "3"), carrier: said.carrier ?? "transport" }));
  const [rows, setRows] = useState<Row[]>(() => said.prices.map((one) => ({
    region: one.region ?? undefined, town: one.town ?? undefined, name: placeName({ en: one.name_en, am: one.name_am }, lang),
    sends: one.days != null, price: one.fee_santim != null ? birr(one.fee_santim) : "", days: one.days != null ? String(one.days) : "", offList: !one.on_the_list,
  })));
  // The place that was added just now: its price is typed next.
  const [fresh, setFresh] = useState("");
  const list = useRef<HTMLParagraphElement>(null);
  const [adding, setAdding] = useState<"" | "region" | "town">("");
  const [regions, setRegions] = useState<Schemas["RegionOut"][]>([]);
  const [saved, setSaved] = useState(false);
  const [failed, setFailed] = useState("");
  const town = placeName({ en: said.town_name_en, am: said.town_name_am }, lang);
  const touch = () => {
    setSaved(false);
    setFailed("");
  };
  const change = (at: number, now: Partial<Row>) => {
    touch();
    setRows(rows.map((row, index) => (index === at ? { ...row, ...now } : row)));
  };
  const add = (row: Pick<Row, "region" | "town" | "name">) => {
    touch();
    setAdding("");
    if (rows.some((one) => (row.region && one.region === row.region) || (row.town && one.town === row.town))) return;
    setFresh(row.region ?? row.town ?? "");
    setRows([...rows, { ...row, sends: true, price: "", days: others.days }]);
  };
  const pickRegion = async () => {
    setAdding("region");
    if (regions.length) return;
    const { data, error } = await browserApi.GET("/api/v1/delivery/towns", {});
    if (data) setRegions(data.regions);
    else {
      setAdding("");
      setFailed(errorCode(error));
    }
  };
  const save = () => act(async () => {
    touch();
    const price = ({ carrier, price: typed, days }: Terms) => ({ carrier, fee_santim: santim(typed), days: Number(days) });
    const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/delivery", {
      params: { path: { seller_id: sellerId } },
      body: {
        own_town: own,
        own: own === "shop" ? price(ownTerms) : null,
        other_towns: other,
        carrier: other === "none" ? null : others.carrier,
        others: other === "all" ? price(others) : null,
        prices: other === "none" ? [] : rows.map((row) => ({ region: row.region ?? null, town: row.town ?? null, ...(row.sends ? { fee_santim: santim(row.price), days: Number(row.days) } : { fee_santim: null, days: null }) })),
      },
    });
    if (error) setFailed(errorCode(error));
    else setSaved(true);
    return !error;
  });
  const tooDear = [...(own === "shop" ? [ownTerms.price] : []), ...(other === "all" ? [others.price] : []), ...(other === "none" ? [] : rows.filter((row) => row.sends).map((row) => row.price))].some((price) => santim(price) > said.max_fee_santim);
  const failure = failed === "delivery_fee_too_high" || (failed === "validation_failed" && tooDear) ? fill(w.tooHigh, { price: formatPrice(said.max_fee_santim, lang) }) : failed ? apiErrorText(t, failed) : "";
  return (
    <form
      method="post"
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <fieldset className={`${CARD} space-y-3 p-4`}>
        <legend className={HEADING}>{fill(w.ownTitle, { town })}</legend>
        {said.markx_prices ? <Choice name="own" value="markx" chosen={own} onChoose={() => { touch(); setOwn("markx"); }}>{w.ownMarkx}</Choice> : null}
        <Choice name="own" value="shop" chosen={own} onChoose={() => { touch(); setOwn("shop"); }}>{w.ownShop}</Choice>
        <Choice name="own" value="none" chosen={own} onChoose={() => { touch(); setOwn("none"); }}>{w.ownNone}</Choice>
        {own === "shop" ? (
          <div className="space-y-3 border-t border-line pt-3">
            <WhoCarries name="own-carrier" chosen={ownTerms.carrier} onChoose={(carrier) => { touch(); setOwnTerms({ ...ownTerms, carrier }); }} t={w} />
            <PriceAndDays of="own" {...ownTerms} most={said.max_fee_santim} onChange={(now) => { touch(); setOwnTerms({ ...ownTerms, ...now }); }} lang={lang} t={w} words={t.apiErrors} />
          </div>
        ) : null}
      </fieldset>

      <fieldset className={`${CARD} space-y-3 p-4`}>
        <legend className={HEADING}>{w.otherTitle}</legend>
        <Choice name="other" value="none" chosen={other} onChoose={() => { touch(); setOther("none"); }}>{w.otherNone}</Choice>
        <Choice name="other" value="all" chosen={other} onChoose={() => { touch(); setOther("all"); }}>{w.otherAll}</Choice>
        <Choice name="other" value="some" chosen={other} onChoose={() => { touch(); setOther("some"); }}>{w.otherSome}</Choice>
        {other === "none" ? null : (
          <div className="space-y-3 border-t border-line pt-3">
            <WhoCarries name="other-carrier" chosen={others.carrier} onChoose={(carrier) => { touch(); setOthers({ ...others, carrier }); }} t={w} />
            {others.carrier === "transport" ? <p className="text-sm text-slate">{w.transportHow}</p> : null}
            {other === "all" ? <PriceAndDays of="others" {...others} most={said.max_fee_santim} onChange={(now) => { touch(); setOthers({ ...others, ...now }); }} lang={lang} t={w} words={t.apiErrors} /> : null}
            <div className="space-y-3 border-t border-line pt-3">
              <p ref={list} tabIndex={-1} className="font-semibold">{other === "all" ? w.exceptions : w.places}</p>
              {rows.length ? (
                <ul className="space-y-3">
                  {rows.map((row, at) => (
                    <li key={row.region ?? row.town}>
                      {/* Each place has the same fields: its name says whose they are. */}
                      <div role="group" aria-label={row.name} className="space-y-2 rounded-card border border-line p-3" data-place={row.region ?? row.town}>
                        <p className="flex flex-wrap items-center justify-between gap-x-3 font-semibold">
                          <span>{row.name}{row.region ? ` (${w.region})` : ""}</span>
                          <button type="button" aria-label={fill(w.takeOut, { place: row.name })} onClick={() => { touch(); setRows(rows.filter((_, index) => index !== at)); list.current?.focus(); }} className={LINK}>{w.remove}</button>
                        </p>
                        <label className="flex min-h-12 items-center gap-3">
                          <input type="checkbox" checked={row.sends} onChange={(event) => change(at, { sends: event.target.checked })} className="h-5 w-5 shrink-0" />
                          {w.weSend}
                        </label>
                        {row.offList ? <p className="text-sm font-semibold text-clay">{w.offList}</p> : null}
                        {row.sends ? <PriceAndDays of={`prices.${at}`} price={row.price} days={row.days} most={said.max_fee_santim} focus={fresh === (row.region ?? row.town)} onChange={(now) => change(at, now)} lang={lang} t={w} words={t.apiErrors} /> : null}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : null}
              {adding === "region" && regions.length ? (
                <label className="block space-y-1">
                  <span className="block text-sm font-semibold">{t.town.region}</span>
                  <select
                    autoFocus
                    defaultValue=""
                    onChange={(event) => {
                      const region = regions.find((one) => one.code === event.target.value);
                      if (region) add({ region: region.code, name: placeName({ en: region.name_en, am: region.name_am }, lang) });
                    }}
                    className={FIELD}
                  >
                    <option value="" disabled>{t.town.chooseRegion}</option>
                    {regions.map((region) => <option key={region.code} value={region.code}>{placeName({ en: region.name_en, am: region.name_am }, lang)}</option>)}
                  </select>
                </label>
              ) : adding === "town" ? (
                <Finder lang={lang} t={t} label={t.town.townField} towns listed optional focus pick={(place) => add({ town: place.zone, name: placeName(place, lang) })} />
              ) : null}
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => void pickRegion()} className={BUTTON_QUIET}>{w.addRegion}</button>
                <button type="button" onClick={() => setAdding("town")} className={BUTTON_QUIET}>{w.addTown}</button>
              </div>
            </div>
          </div>
        )}
      </fieldset>

      <p className="text-sm text-slate">{fill(w.most, { price: formatPrice(said.max_fee_santim, lang) })} {w.keeps}</p>
      <button type="submit" disabled={busy} className={`${BUTTON} w-full sm:w-auto`}>{w.save}</button>
      {saved ? <DoneLine words={w.saved} /> : null}
      {failure ? <ProblemNotice code={failed} text={failure} retry="submit" busy={busy} /> : null}
    </form>
  );
}
