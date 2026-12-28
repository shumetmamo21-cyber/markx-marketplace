"use client";

import { useState } from "react";

import { browserApi } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { type MyPlace, placeName } from "@/lib/my-place";
import { findPlaces } from "@/lib/places";
import type { FinderWords } from "@/lib/place-words";

import { PlaceField } from "../PlaceField";
import { field, StaffForm } from "./StaffForm";

type Schemas = components["schemas"];
type Town = Schemas["StaffTownOut"];
type Region = Schemas["RegionOut"];
type T = Pick<Messages, "admin" | "apiErrors" | "places">;

const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

function Fields({ town, name, regions, region, lang, t }: { town?: Town; name?: string; regions: Region[]; region?: string; lang: Locale; t: T["places"] }) {
  const amharic = name !== undefined && /[\u1200-\u135a]/.test(name);
  const line = (key: string, label: string, value: string, required = true) => (
    <label className="block space-y-1"><span className="block text-sm font-semibold">{label}</span><input name={key} required={required} maxLength={key === "other_names" ? 400 : 80} defaultValue={value} className={field} /></label>
  );
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        {line("name_am", t.nameAm, town?.name_am ?? (amharic ? name : "") ?? "")}
        {line("name_en", t.nameEn, town?.name_en ?? (amharic ? "" : name) ?? "")}
      </div>
      {line("other_names", t.others, town?.other_names ?? "", false)}
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{t.region}</span>
        <select name="region" required defaultValue={town?.region ?? region ?? ""} className={field}>
          <option value="" disabled>{t.chooseRegion}</option>
          {regions.map((one) => <option key={one.code} value={one.code}>{placeName({ en: one.name_en, am: one.name_am }, lang)}</option>)}
        </select>
      </label>
    </>
  );
}

const named = (form: FormData) => ({ name_am: text(form, "name_am"), name_en: text(form, "name_en"), other_names: text(form, "other_names"), region: text(form, "region") });

/** A town that the list does not have (D-180). `name`: as somebody typed it; then their addresses and
 * their shop stand in the town from now on. */
export function NewTownForm({ regions, region, name, lang, t }: { regions: Region[]; region?: string; name?: string; lang: Locale; t: T }) {
  return (
    <StaffForm t={t} label={t.places.add} clears onSubmit={(form) => browserApi.POST("/api/v1/admin/delivery/towns", { body: named(form) })}>
      <Fields regions={regions} region={region} name={name} lang={lang} t={t.places} />
    </StaffForm>
  );
}

/** Finds a town of the list by its name, in both languages, and corrects it or takes it off. */
export function TownList({ towns, regions, lang, t }: { towns: Town[]; regions: Region[]; lang: Locale; t: T }) {
  const w = t.places;
  const [typed, setTyped] = useState("");
  const found = findPlaces(towns.map((town) => ({ ...town, others: town.other_names })), typed);
  const regionOf = (code: string) => {
    const one = regions.find((region) => region.code === code);
    return one ? placeName({ en: one.name_en, am: one.name_am }, lang) : code;
  };
  return (
    <div className="space-y-3">
      <label className="block space-y-1"><span className="block text-sm font-semibold">{w.find}</span><input type="search" value={typed} onChange={(event) => setTyped(event.target.value)} className={field} /></label>
      <p role="status" className="text-sm text-slate">{typed.trim() ? fill(w.found, { count: found.length }) : fill(w.many, { count: towns.length })}</p>
      <ul className="space-y-2">
        {found.map((town) => (
          <li key={town.id} className="rounded-card border border-line bg-white px-3" data-town={town.code}>
            <details>
              <summary className="min-h-12 cursor-pointer py-3 wrap-anywhere">
                <span className="font-semibold">{town.name_am} · {town.name_en}</span> <span className="text-sm text-slate">{regionOf(town.region)}</span>
                {town.is_active ? null : <span className="ml-2 text-sm font-semibold text-clay">{w.isOff}</span>}
              </summary>
              <div className="pb-3">
                <StaffForm t={t} label={w.correct} onSubmit={(form) => browserApi.PATCH("/api/v1/admin/delivery/towns/{town_id}", { params: { path: { town_id: town.id } }, body: { ...named(form), is_active: form.get("is_active") === "on" } })}>
                  <Fields town={town} regions={regions} lang={lang} t={w} />
                  <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="is_active" defaultChecked={town.is_active} className="h-5 w-5" />{w.isOn}</label>
                </StaffForm>
              </div>
            </details>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function RegionForm({ region, t }: { region: Region; t: T }) {
  const w = t.places;
  return (
    <StaffForm t={t} label={w.correct} onSubmit={(form) => browserApi.PATCH("/api/v1/admin/delivery/regions/{code}", { params: { path: { code: region.code } }, body: { name_am: text(form, "name_am"), name_en: text(form, "name_en") } })}>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block space-y-1"><span className="block text-sm font-semibold">{w.nameAm}</span><input name="name_am" required maxLength={80} defaultValue={region.name_am} className={field} /></label>
        <label className="block space-y-1"><span className="block text-sm font-semibold">{w.nameEn}</span><input name="name_en" required maxLength={80} defaultValue={region.name_en} className={field} /></label>
      </div>
    </StaffForm>
  );
}

/** The town in which a shop stands, when it moved or was written down wrongly. */
export function ShopTownForm({ sellerId, lang, t }: { sellerId: string; lang: Locale; t: T & { town: FinderWords } }) {
  const [town, setTown] = useState<MyPlace | null>(null);
  return (
    <StaffForm t={t} label={t.places.putThere} onSubmit={() => browserApi.PUT("/api/v1/admin/sellers/{seller_id}/town", { params: { path: { seller_id: sellerId } }, body: { town: town?.zone ?? "", place_name: town?.typed ? town.en : null } })}>
      <PlaceField lang={lang} t={t} value={town} onChange={setTown} label={t.town.townField} towns />
    </StaffForm>
  );
}
