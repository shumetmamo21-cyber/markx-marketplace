"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { browserApi, errorCode, sendForm, UPLOAD_TIMEOUT_MS } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import type { Messages } from "@/lib/i18n";
import { tellNextPage } from "@/lib/next-page";
import { rulesChanged } from "@/lib/rules-changed";
import { PAPER, shrinkPhoto } from "@/lib/shrink-photo";
import { APPLICATION_FIELDS, LEGAL_FIELDS } from "@/lib/typed-kept";
import { AREA, BUTTON_QUIET, FIELD, FILE, LINK } from "@/lib/ui";

import { Field, optional, SellerForm, type T, text } from "./SellerForm";
import { useTyped } from "./useTyped";

// The seller dashboard's forms (blueprint I.5, C.3). Each sends what the
// member typed and shows the API's answer in words; the API checks the role,
// the shop's state and every value again. Nothing here decides a rule.

type Schemas = components["schemas"];

// -- applying ------------------------------------------------------------------------

/** `rules`: the terms for shops that hold today (D-153), read and accepted here; none until
 * the founder has published them. */
export function ApplicationForm({ lang, who, individualEnabled, t, kinds, rules }: { lang: string; /** The account, whose words the phone keeps. */ who: string; individualEnabled: boolean; t: T; kinds: Messages["labels"]["sellerKind"]; rules: { version: number; read: string; accept: string } | null }) {
  const router = useRouter();
  const s = t.seller;
  const typed = useTyped(`new:${who}`, APPLICATION_FIELDS);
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

// -- documents -----------------------------------------------------------------------

/** Once a shop is approved, or its application is with MarkX: another paper beside the ones
 * that are there. While it applies, each paper has a box of its own (`ApplicationBoxes`). */
export function DocumentUploadForm({ sellerId, t, types }: { sellerId: string; t: T; types: Messages["labels"]["docType"] }) {
  const s = t.seller;
  return (
    <SellerForm
      t={t}
      label={s.docUpload}
      done={s.docUploaded}
      reset
      onSubmit={async (form) => {
        if (!text(form, "expires_on")) form.delete("expires_on");
        const photo = form.get("file");
        const small = photo instanceof File ? await shrinkPhoto(photo, PAPER) : null;
        if (small) form.set("file", small, small.name);
        const { ok, body } = await sendForm(`/api/v1/seller/${sellerId}/documents`, form, UPLOAD_TIMEOUT_MS + (small?.size ?? 0) / 20);
        return ok ? {} : { error: body };
      }}
    >
      <Field label={s.docType}>
        <select name="doc_type" className={FIELD}>
          {(Object.keys(types) as (keyof typeof types)[]).map((type) => <option key={type} value={type}>{types[type]}</option>)}
        </select>
      </Field>
      <Field label={s.docFile}><input name="file" type="file" accept="image/jpeg,image/png,image/webp" required className={FILE} /></Field>
      <Field label={s.docExpires}><input name="expires_on" type="date" className={FIELD} /></Field>
    </SellerForm>
  );
}

// -- the store, the legal details, the payout account ---------------------------------

/** `fixed`: the shop was approved, and its web address stays as it is
 * (store_slug_locked): it is read here, not typed. */
export function StoreForm({ sellerId, store, fixed, t }: { sellerId: string; store: Schemas["StoreOut"]; fixed: boolean; t: T }) {
  const s = t.seller;
  return (
    <SellerForm
      t={t}
      label={s.save}
      onSubmit={(form) =>
        browserApi.PATCH("/api/v1/seller/{seller_id}/store", {
          params: { path: { seller_id: sellerId } },
          body: {
            name: text(form, "name"),
            ...(!fixed && text(form, "slug") !== store.slug ? { slug: text(form, "slug") } : {}),
            description: text(form, "description"),
            working_hours: text(form, "working_hours"),
            areas_served: text(form, "areas_served").split("\n").map((line) => line.trim()).filter(Boolean),
            return_policy: text(form, "return_policy"),
            telegram_channel: text(form, "telegram_channel"),
          },
        })
      }
    >
      <Field label={s.storeName}><input name="name" required maxLength={200} defaultValue={store.name} className={FIELD} /></Field>
      {fixed ? (
        <div className="space-y-1">
          <p className="text-sm font-semibold">{s.storeLink}</p>
          <p className="wrap-anywhere">{store.slug}</p>
          <p className="text-sm text-slate">{t.apiErrors.store_slug_locked}</p>
        </div>
      ) : (
        <Field label={s.storeLink} hint={s.storeSlugHint}><input name="slug" required minLength={3} maxLength={60} pattern="[a-z0-9]+(-[a-z0-9]+)*" defaultValue={store.slug} className={FIELD} /></Field>
      )}
      <Field label={s.storeDescription}><textarea name="description" maxLength={5000} rows={4} defaultValue={store.description} className={AREA} /></Field>
      <Field label={s.storeHours}><input name="working_hours" maxLength={300} defaultValue={store.working_hours} className={FIELD} /></Field>
      <Field label={s.storeAreas}><textarea name="areas_served" rows={3} defaultValue={store.areas_served.join("\n")} className={AREA} /></Field>
      <Field label={s.storeReturns}><textarea name="return_policy" maxLength={5000} rows={3} defaultValue={store.return_policy} className={AREA} /></Field>
      <Field label={s.storeTelegram}><input name="telegram_channel" pattern="@[A-Za-z0-9_]{5,32}" defaultValue={store.telegram_channel ?? ""} className={FIELD} /></Field>
    </SellerForm>
  );
}

export function LegalForm({ sellerId, legal, t }: { sellerId: string; legal: Schemas["LegalOut"]; t: T }) {
  const s = t.seller;
  const typed = useTyped(`${sellerId}:legal`, LEGAL_FIELDS);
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
      <Field label={s.shopAddress}><textarea name="shop_address" required minLength={3} maxLength={500} rows={2} defaultValue={legal.shop_address} className={AREA} /></Field>
      <LocationFields latitude={legal.shop_latitude ?? null} longitude={legal.shop_longitude ?? null} t={t} />
    </SellerForm>
  );
}

/** The one legal detail that a shop changes by itself once MarkX has the
 * others for checking (blueprint D.3): the API refuses a request that names
 * any of them (application_locked). */
export function ShopPhoneForm({ sellerId, phone, t }: { sellerId: string; phone: string; t: T }) {
  const s = t.seller;
  return (
    <SellerForm
      t={t}
      label={s.save}
      onSubmit={(form) =>
        browserApi.PATCH("/api/v1/seller/{seller_id}/legal", {
          params: { path: { seller_id: sellerId } },
          body: { contact_phone: text(form, "contact_phone") },
        })
      }
    >
      <Field label={s.contactPhone} hint={s.contactPhoneHint}><input name="contact_phone" type="tel" required minLength={9} maxLength={24} defaultValue={phone} className={FIELD} /></Field>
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

// -- a new offer ---------------------------------------------------------------------

export function AddOfferForm({ lang, sellerId, product, variants, defaultLowStock, t, conditions }: {
  lang: string;
  sellerId: string;
  /** Its name, for the words the list of offers says it with. */
  product: string;
  variants: { id: string; label: string }[];
  /** The API's own default, read from its description by the page. */
  defaultLowStock: number | undefined;
  t: T;
  conditions: Messages["condition"];
}) {
  const router = useRouter();
  const s = t.seller;
  return (
    <SellerForm
      t={t}
      label={s.addOfferSend}
      onSubmit={async (form) => {
        const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/offers", {
          params: { path: { seller_id: sellerId }, query: { lang: lang as "am" | "en" } },
          body: {
            variant_id: text(form, "variant_id"),
            condition: text(form, "condition") as Schemas["OfferIn"]["condition"],
            price_santim: Math.round(Number(text(form, "price")) * 100),
            quantity: Number(text(form, "quantity")),
            warranty_months: Number(text(form, "warranty_months") || 0),
            warranty_note: optional(form, "warranty_note"),
            delivers_by_seller_rider: form.get("rider") === "on",
            delivers_by_partner_courier: form.get("courier") === "on",
            offers_shop_collection: form.get("collection") === "on",
            low_stock_threshold: Number(text(form, "low_stock_threshold")),
          },
        });
        if (data) {
          tellNextPage("offer-added", product);
          router.push(`/${lang}/seller/${sellerId}/offers`);
        }
        return { error };
      }}
    >
      <Field label={s.addOfferVariant}>
        <select name="variant_id" className={FIELD}>
          {variants.map((variant) => <option key={variant.id} value={variant.id}>{variant.label}</option>)}
        </select>
      </Field>
      <Field label={s.addOfferCondition}>
        <select name="condition" className={FIELD}>
          {(["new", "open_box", "refurbished", "used"] as const).map((condition) => <option key={condition} value={condition}>{conditions[condition]}</option>)}
        </select>
      </Field>
      <Field label={s.addOfferPrice}><input name="price" type="number" required min={1} step="0.01" inputMode="decimal" className={FIELD} /></Field>
      <Field label={s.addOfferQuantity}><input name="quantity" type="number" required min={0} step={1} inputMode="numeric" className={FIELD} /></Field>
      <Field label={s.addOfferWarranty}><input name="warranty_months" type="number" min={0} max={120} step={1} defaultValue={0} inputMode="numeric" className={FIELD} /></Field>
      <Field label={s.addOfferWarrantyNote}><input name="warranty_note" maxLength={300} className={FIELD} /></Field>
      <fieldset className="space-y-1">
        <legend className="text-sm font-semibold">{s.addOfferDelivery}</legend>
        <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="collection" defaultChecked className="h-5 w-5" />{s.addOfferCollection}</label>
        <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="rider" className="h-5 w-5" />{s.addOfferRider}</label>
        <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="courier" className="h-5 w-5" />{s.addOfferCourier}</label>
      </fieldset>
      <Field label={s.addOfferLowStock}><input name="low_stock_threshold" type="number" required min={0} max={10000} step={1} defaultValue={defaultLowStock} inputMode="numeric" className={FIELD} /></Field>
    </SellerForm>
  );
}
