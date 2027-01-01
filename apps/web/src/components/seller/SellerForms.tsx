"use client";

import { useRouter } from "next/navigation";

import { priceToSantim } from "@/lib/amounts";
import { browserApi, sendForm, UPLOAD_TIMEOUT_MS } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { goesOf } from "@/lib/goes";
import type { Locale, Messages } from "@/lib/i18n";
import { tellNextPage } from "@/lib/next-page";
import { PAPER, shrinkPhoto } from "@/lib/shrink-photo";
import type { LegalWords } from "@/lib/shop-form-words";
import { AREA, FIELD, FILE } from "@/lib/ui";
import type { ListingErrors } from "@/lib/listing-errors";
import type { GoesWords } from "@/lib/place-words";
import type { StoreWords } from "@/lib/store-words";

import { BirrField } from "../BirrField";
import { OfferDelivery } from "./OfferDelivery";
import { Field, optional, SellerForm, text } from "./SellerForm";

// The seller dashboard's forms (blueprint I.5, C.3). Each sends what the
// member typed and shows the API's answer in words; the API checks the role,
// the shop's state and every value again. Nothing here decides a rule.

type Schemas = components["schemas"];

// -- documents -----------------------------------------------------------------------

/** The words of the form for a paper, and only those (D-084). */
export type PaperWords = Pick<Messages, "apiErrors"> & { seller: Pick<Messages["seller"], "saved" | "docUpload" | "docUploaded" | "docType" | "docFile" | "docExpires"> };

/** Once a shop is approved, or its application is with MarkX: another paper beside the ones
 * that are there. While it applies, each paper has a box of its own (`ApplicationBoxes`). */
export function DocumentUploadForm({ sellerId, t, types }: { sellerId: string; t: PaperWords; types: Messages["labels"]["docType"] }) {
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
export function StoreForm({ sellerId, store, fixed, t }: { sellerId: string; store: Schemas["StoreOut"]; fixed: boolean; t: { seller: StoreWords; apiErrors: Messages["apiErrors"] } }) {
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
      <Field label={s.storeAreas}><textarea name="areas_served" rows={3} defaultValue={store.areas_served.join("\n")} className={AREA} /></Field>
      <Field label={s.storeReturns}><textarea name="return_policy" maxLength={5000} rows={3} defaultValue={store.return_policy} className={AREA} /></Field>
      <Field label={s.storeTelegram}><input name="telegram_channel" pattern="@[A-Za-z0-9_]{5,32}" defaultValue={store.telegram_channel ?? ""} className={FIELD} /></Field>
    </SellerForm>
  );
}

/** The one legal detail that a shop changes by itself once MarkX has the
 * others for checking (blueprint D.3): the API refuses a request that names
 * any of them (application_locked). */
export function ShopPhoneForm({ sellerId, phone, t }: { sellerId: string; phone: string; t: LegalWords }) {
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

// -- a new offer ---------------------------------------------------------------------

export function AddOfferForm({ lang, sellerId, said, product, variants, defaultLowStock, t, conditions }: {
  lang: Locale;
  sellerId: string;
  /** Its name, for the words the list of offers says it with. */
  product: string;
  variants: { id: string; label: string }[];
  /** The API's own default, read from its description by the page. */
  defaultLowStock: number | undefined;
  /** Where the shop sends (D-180). */
  said: Schemas["ShopDeliveryOut"];
  t: Pick<Messages, "seller"> & { apiErrors: ListingErrors; sending: GoesWords };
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
          params: { path: { seller_id: sellerId }, query: { lang } },
          body: {
            variant_id: text(form, "variant_id"),
            condition: text(form, "condition") as Schemas["OfferIn"]["condition"],
            price_santim: priceToSantim(text(form, "price")) ?? 0,
            quantity: Number(text(form, "quantity")),
            warranty_months: Number(text(form, "warranty_months") || 0),
            warranty_note: optional(form, "warranty_note"),
            ...goesOf(form),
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
      {/* Where there is only one, there is nothing to choose (D-200); but the shop reads which one it is, so
          that nobody offers the phone with 128 GB for the one with 256. */}
      {variants.length === 1 ? (
        <>
          <input type="hidden" name="variant_id" value={variants[0]!.id} />
          {variants[0]!.label ? <p className="text-sm"><span className="font-semibold">{s.addOfferVariant}{lang === "am" ? "፦" : ":"}</span> {variants[0]!.label}</p> : null}
        </>
      ) : (
        <Field label={s.addOfferVariant}>
          <select name="variant_id" className={FIELD}>
            {variants.map((variant) => <option key={variant.id} value={variant.id}>{variant.label}</option>)}
          </select>
        </Field>
      )}
      <Field label={s.addOfferCondition}>
        <select name="condition" className={FIELD}>
          {(["new", "open_box", "refurbished", "used"] as const).map((condition) => <option key={condition} value={condition}>{conditions[condition]}</option>)}
        </select>
      </Field>
      <Field label={s.addOfferPrice}><BirrField name="price" words={t.apiErrors} required className={FIELD} /></Field>
      <Field label={s.addOfferQuantity}><input name="quantity" type="number" required min={0} step={1} inputMode="numeric" className={FIELD} /></Field>
      <Field label={s.addOfferWarranty}><input name="warranty_months" type="number" min={0} max={120} step={1} defaultValue={0} inputMode="numeric" className={FIELD} /></Field>
      <Field label={s.addOfferWarrantyNote}><input name="warranty_note" maxLength={300} className={FIELD} /></Field>
      <fieldset className="space-y-1">
        <legend className="text-sm font-semibold">{s.addOfferDelivery}</legend>
        <OfferDelivery said={said} lang={lang} href={`/${lang}/seller/${sellerId}/delivery`} t={t} />
      </fieldset>
      <Field label={s.addOfferLowStock}><input name="low_stock_threshold" type="number" required min={0} max={10000} step={1} defaultValue={defaultLowStock} inputMode="numeric" className={FIELD} /></Field>
    </SellerForm>
  );
}
