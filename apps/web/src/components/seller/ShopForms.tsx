"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import type { Locale, Messages } from "@/lib/i18n";
import type { MyPlace } from "@/lib/my-place";
import { rulesChanged } from "@/lib/rules-changed";
import { APPLICATION_FIELDS, LEGAL_FIELDS } from "@/lib/typed-kept";
import { AREA, BUTTON_QUIET, FIELD, LINK } from "@/lib/ui";
import type { FinderWords } from "@/lib/place-words";

import { PlaceField } from "../PlaceField";
import { Field, optional, SellerForm, type T, text } from "./SellerForm";
import { useTypedWithTown } from "./useTyped";

// The two forms that ask in which town a shop stands (D-180), in a file of their own: only their
// pages load the search in the list of towns.

type Schemas = components["schemas"];

// -- applying ------------------------------------------------------------------------

/** `rules`: the terms for shops that hold today (D-153), read and accepted here; none until
 * the founder has published them. */
export function ApplicationForm({ lang, who, individualEnabled, t, kinds, rules }: { lang: Locale; /** The account, whose words the phone keeps. */ who: string; individualEnabled: boolean; t: T & { town: FinderWords }; kinds: Messages["labels"]["sellerKind"]; rules: { version: number; read: string; accept: string } | null }) {
  const router = useRouter();
  const s = t.seller;
  const { typed, town, setTown, field } = useTypedWithTown(`new:${who}`, APPLICATION_FIELDS, null);
  return (
    <SellerForm
      t={t}
      typed={typed}
      label={s.applySend}
      onSubmit={async (form) => {
        const { data, error } = await browserApi.POST("/api/v1/seller/applications", {
          body: {
            kind: (text(form, "kind") || "business") as Schemas["ApplicationIn"]["kind"],
            legal_name: text(form, "legal_name"),
            trade_name: text(form, "trade_name"),
            tin: optional(form, "tin"),
            licence_number: optional(form, "licence_number"),
            contact_phone: text(form, "contact_phone"),
            // Where a town is not on the list, its region's "another place" with the typed name.
            town: town?.zone ?? "",
            place_name: town?.typed ? town.en : null,
            shop_address: text(form, "shop_address"),
            store_slug: optional(form, "store_slug"),
            rules_version: rules && form.get("rules") ? rules.version : undefined,
          },
        });
        if (data) router.push(`/${lang}/seller/${data.id}`);
        if (error && rulesChanged(errorCode(error))) router.refresh(); // what was typed stays (D-155)
        return { error };
      }}
    >
      {individualEnabled ? (
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold">{s.kind}</legend>
          {(["business", "individual"] as const).map((kind) => (
            <label key={kind} className="flex min-h-12 items-center gap-3">
              <input type="radio" name="kind" value={kind} defaultChecked={kind === "business"} className="h-5 w-5" />
              {kinds[kind]}
            </label>
          ))}
        </fieldset>
      ) : null}
      <Field label={s.legalName}><input name="legal_name" required maxLength={200} className={FIELD} /></Field>
      <Field label={s.tradeName}><input name="trade_name" required maxLength={200} className={FIELD} /></Field>
      <Field label={s.tin}><input name="tin" inputMode="numeric" minLength={10} maxLength={20} className={FIELD} /></Field>
      <Field label={s.licence}><input name="licence_number" maxLength={60} className={FIELD} /></Field>
      <Field label={s.contactPhone}><input name="contact_phone" type="tel" required minLength={9} maxLength={24} className={FIELD} /></Field>
      <PlaceField lang={lang} t={t} value={town} onChange={setTown} label={s.shopTown} towns />
      <input type="hidden" name="town" value={field} />
      <Field label={s.shopAddress}><textarea name="shop_address" required minLength={3} maxLength={500} rows={2} className={AREA} /></Field>
      <Field label={s.storeSlug} hint={s.storeSlugHint}><input name="store_slug" minLength={3} maxLength={60} pattern="[a-z0-9]+(-[a-z0-9]+)*" className={FIELD} /></Field>
      {rules ? (
        <div>
          <a href={`/${lang}/rules/shops`} target="_blank" rel="noopener" className={LINK}>{rules.read}</a>
          <label className="flex min-h-12 items-center gap-3">
            {/* A yes is for one version: with a new one the box is empty again. */}
            <input key={rules.version} type="checkbox" name="rules" required className="h-5 w-5 shrink-0" />
            <span>{rules.accept}</span>
          </label>
        </div>
      ) : null}
    </SellerForm>
  );
}

// -- the legal details ----------------------------------------------------------------

export function LegalForm({ lang, sellerId, legal, t }: { lang: Locale; sellerId: string; legal: Schemas["LegalOut"]; t: T & { town: FinderWords } }) {
  const s = t.seller;
  const stands: MyPlace = { zone: legal.town.town_code, area: legal.town.town_code, en: legal.town.town_name_en, am: legal.town.town_name_am, ...(legal.place_name ? { typed: true } : {}) };
  const { typed, town, setTown, field } = useTypedWithTown(`${sellerId}:legal`, LEGAL_FIELDS, stands);
  return (
    <SellerForm
      t={t}
      typed={typed}
      label={s.save}
      onSubmit={(form) =>
        browserApi.PATCH("/api/v1/seller/{seller_id}/legal", {
          params: { path: { seller_id: sellerId } },
          body: {
            legal_name: text(form, "legal_name"),
            trade_name: text(form, "trade_name"),
            tin: optional(form, "tin"),
            licence_number: optional(form, "licence_number"),
            contact_phone: text(form, "contact_phone"),
            ...(town ? { town: town.zone, place_name: town.typed ? town.en : null } : {}),
            shop_address: text(form, "shop_address"),
            // Both or neither: the API refuses half a pin (pin_incomplete).
            shop_latitude: text(form, "latitude") ? Number(text(form, "latitude")) : null,
            shop_longitude: text(form, "longitude") ? Number(text(form, "longitude")) : null,
          },
        })
      }
    >
      <Field label={s.legalName}><input name="legal_name" required maxLength={200} defaultValue={legal.legal_name} className={FIELD} /></Field>
      <Field label={s.tradeName}><input name="trade_name" required maxLength={200} defaultValue={legal.trade_name} className={FIELD} /></Field>
      <Field label={s.tin}><input name="tin" inputMode="numeric" minLength={10} maxLength={20} defaultValue={legal.tin ?? ""} className={FIELD} /></Field>
      <Field label={s.licence}><input name="licence_number" maxLength={60} defaultValue={legal.licence_number ?? ""} className={FIELD} /></Field>
      <Field label={s.contactPhone}><input name="contact_phone" type="tel" required minLength={9} maxLength={24} defaultValue={legal.contact_phone} className={FIELD} /></Field>
      <PlaceField lang={lang} t={t} value={town} onChange={setTown} label={s.shopTown} towns />
      <input type="hidden" name="town" value={field} />
      <Field label={s.shopAddress}><textarea name="shop_address" required minLength={3} maxLength={500} rows={2} defaultValue={legal.shop_address} className={AREA} /></Field>
      <LocationFields latitude={legal.shop_latitude ?? null} longitude={legal.shop_longitude ?? null} t={t} />
    </SellerForm>
  );
}

/** The shop's pin: typed, or taken from the phone while standing in the shop. */
function LocationFields({ latitude, longitude, t }: { latitude: number | null; longitude: number | null; t: T }) {
  const s = t.seller;
  const [lat, setLat] = useState(latitude === null ? "" : String(latitude));
  const [lon, setLon] = useState(longitude === null ? "" : String(longitude));
  const [failed, setFailed] = useState(false);
  return (
    <fieldset className="space-y-2 rounded-card border border-line p-4">
      <legend className="text-sm font-semibold">{s.locationTitle}</legend>
      <p className="text-sm text-slate">{s.locationHint}</p>
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label={s.latitude}><input name="latitude" type="number" step="any" min={-90} max={90} inputMode="decimal" value={lat} onChange={(e) => setLat(e.target.value)} className={FIELD} /></Field>
        <Field label={s.longitude}><input name="longitude" type="number" step="any" min={-180} max={180} inputMode="decimal" value={lon} onChange={(e) => setLon(e.target.value)} className={FIELD} /></Field>
      </div>
      <button
        type="button"
        className={`${BUTTON_QUIET} text-sm`}
        onClick={() => {
          setFailed(false);
          if (!("geolocation" in navigator)) return setFailed(true);
          navigator.geolocation.getCurrentPosition(
            (position) => {
              setLat(position.coords.latitude.toFixed(6));
              setLon(position.coords.longitude.toFixed(6));
            },
            () => setFailed(true),
            { enableHighAccuracy: true, timeout: 15_000 },
          );
        }}
      >
        {s.useLocation}
      </button>
      {failed ? <p role="alert" className="text-sm font-semibold text-clay">{s.locationFailed}</p> : null}
    </fieldset>
  );
}
