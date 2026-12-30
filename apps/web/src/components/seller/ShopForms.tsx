"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import type { Locale, Messages } from "@/lib/i18n";
import type { MyPlace } from "@/lib/my-place";
import { rulesChanged } from "@/lib/rules-changed";
import { type ApplicationWords, type LegalWords } from "@/lib/shop-form-words";
import { APPLICATION_FIELDS, LEGAL_FIELDS } from "@/lib/typed-kept";
import { AREA, BUTTON_QUIET, FIELD, LINK } from "@/lib/ui";

import { PlaceField } from "../PlaceField";
import { Field, optional, SellerForm, text } from "./SellerForm";
import { useTypedWithTown } from "./useTyped";

// The two forms that ask in which town a shop stands (D-180), in a file of their own: only their
// pages load the search in the list of towns.

type Schemas = components["schemas"];

// -- applying ------------------------------------------------------------------------

/** `rules`: the terms for shops that hold today (D-153), read and accepted here; none until
 * the founder has published them. */
export function ApplicationForm({ lang, who, individualEnabled, t, kinds, rules }: { lang: Locale; /** The account, whose words the phone keeps. */ who: string; individualEnabled: boolean; t: ApplicationWords; kinds: Messages["labels"]["sellerKind"]; rules: { version: number; read: string; accept: string } | null }) {
  const router = useRouter();
  const s = t.seller;
  const { typed, town, setTown, field } = useTypedWithTown(`new:${who}`, APPLICATION_FIELDS, null);
  const [name, setName] = useState("");
  const link = useRef("");
  const [again, setAgain] = useState(0);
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
        // Another shop took the link that MarkX had written: the next one is written at once.
        if (error && errorCode(error) === "store_slug_taken" && text(form, "store_slug") === link.current) setAgain((n) => n + 1);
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
      <Field label={s.tradeName}><input name="trade_name" required maxLength={200} onChange={(event) => setName(event.target.value)} className={FIELD} /></Field>
      <Field label={s.tin}><input name="tin" inputMode="numeric" minLength={10} maxLength={20} className={FIELD} /></Field>
      <Field label={s.licence}><input name="licence_number" maxLength={60} className={FIELD} /></Field>
      <Field label={s.contactPhone}><input name="contact_phone" type="tel" required minLength={9} maxLength={24} className={FIELD} /></Field>
      <PlaceField lang={lang} t={t} value={town} onChange={setTown} label={s.shopTown} towns />
      <input type="hidden" name="town" value={field} />
      <Field label={s.shopAddress}><textarea name="shop_address" required minLength={3} maxLength={500} rows={2} className={AREA} /></Field>
      <LinkField lang={lang} label={s.storeSlug} hint={s.storeSlugMade} name={name} again={again} back={typed.back} madeRef={link} keep={typed.keep} />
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

/** The link of the shop, written from its name by the API and shown whole before the application goes
 * out (D-192). `madeRef`: what MarkX wrote there. It follows the name; as soon as somebody has typed in the
 * field it is theirs, and nothing is written there again until it is empty. Whose it is stands beside it
 * in the form, so that the phone keeps that too; `back`: what it kept stands in the form again. While the
 * link of a new name is on its way the field is empty, so that the link of an older name never goes out:
 * without an answer the API writes it when the application arrives. */
function LinkField({ lang, label, hint, name, again, back, madeRef, keep }: { lang: Locale; label: string; hint: string; name: string; again: number; back: boolean; madeRef: { current: string }; keep: (form: HTMLFormElement | null) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const by = useRef<HTMLInputElement>(null);
  const [link, setLink] = useState("");
  const [host, setHost] = useState("");
  useEffect(() => {
    const field = input.current, whose = by.current;
    if (!field || !whose) return;
    setHost(window.location.host);
    setLink(field.value);
    // Where nobody wrote down whose it is, it is the shop's.
    const own = () => field.value !== "" && whose.value !== MARKX;
    if (own()) return;
    madeRef.current = field.value;
    const called = (name || (field.form?.elements.namedItem("trade_name") as HTMLInputElement | null)?.value || "").trim();
    // What came back belongs to the name that came back with it.
    if (!called || (field.value && !name && !again)) return;
    const write = (slug: string) => {
      madeRef.current = field.value = slug;
      whose.value = MARKX;
      setLink(slug);
      keep(field.form);
    };
    write("");
    let over = false;
    const wait = setTimeout(async () => {
      const { data } = await browserApi.GET("/api/v1/seller/link", { params: { query: { name: called } } }).catch(() => ({ data: undefined }));
      if (!over && data && !own()) write(data.slug);
    }, name ? 400 : 0);
    return () => {
      over = true;
      clearTimeout(wait);
    };
  }, [name, again, back, madeRef, keep]);
  return (
    <div className="space-y-1">
      <Field label={label}>
        <input
          ref={input} name="store_slug" minLength={3} maxLength={60} pattern="[a-z0-9]+(-[a-z0-9]+)*" autoCapitalize="none" autoCorrect="off" spellCheck={false} aria-describedby="shop-link shop-link-hint" className={FIELD}
          onChange={({ target }) => {
            if (by.current) by.current.value = "";
            setLink(target.value);
            keep(target.form);
          }}
        />
      </Field>
      {/* Without a value from here: React would write it again with every change of the page. */}
      <input ref={by} type="hidden" name="store_slug_by" />
      <p id="shop-link" className="min-h-6 wrap-anywhere font-semibold text-pine" data-shop-link="">{link && host ? `${host}/${lang}/s/${link}` : ""}</p>
      <p id="shop-link-hint" className="text-sm text-slate">{hint}</p>
    </div>
  );
}

/** Who wrote the link that stands in the field; empty: the shop did. */
const MARKX = "markx";

// -- the legal details ----------------------------------------------------------------

export function LegalForm({ lang, sellerId, legal, t }: { lang: Locale; sellerId: string; legal: Schemas["LegalOut"]; t: LegalWords }) {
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
function LocationFields({ latitude, longitude, t }: { latitude: number | null; longitude: number | null; t: LegalWords }) {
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
