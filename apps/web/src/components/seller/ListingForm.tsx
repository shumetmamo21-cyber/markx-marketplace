"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { errorCode, sendForm } from "@/lib/api/browser";
import { DIGITAL_FILE_ACCEPT, DIGITAL_FILE_MAX_BYTES, DIGITAL_KINDS, type DigitalKind, digitalFileProblem } from "@/lib/digital";
import { apiErrorText, fill, type Messages } from "@/lib/i18n";
import { LISTING_CONDITIONS, listingRequest, MADE_TO_ORDER_MAX_DAYS } from "@/lib/listing";
import { withShrunkPhotos } from "@/lib/shrink-photo";

import { ProblemNotice } from "../Resilience";
import { DigitalSteps } from "../DigitalSteps";

type Props = {
  lang: string;
  sellerId: string;
  categories: { id: string; label: string }[];
  t: Pick<Messages, "listings" | "banned" | "condition" | "apiErrors" | "digital">;
};

const field = "min-h-12 w-full rounded-card border border-line bg-white px-3";
const box = "w-full rounded-card border border-line bg-white p-3";
const step = "space-y-3 rounded-card border border-line bg-white p-4";
const fileInput = "block w-full max-w-full text-sm file:mr-3 file:min-h-12 file:rounded-card file:border file:border-highland file:bg-white file:px-4 file:font-semibold";
const BANNED = ["weapons", "drugs", "counterfeit", "stolen", "pirated", "adult", "wildlife", "other"] as const;

// A shop lists anything legal from its phone, in four short steps (D-114):
// photos, what it is, price and stock (or made to order), delivery. English
// is enough. The list of things never sold is shown before the button, and
// the shop confirms it; the API refuses an obviously banned listing anyway.
// The listing goes live at once and is moderated afterwards (P-114-4).
//
// A digital item (D-115) has the same first steps; instead of stock and
// delivery the shop says how the buyer gets it: a file MarkX keeps (sent
// right after the listing is made, as it is, never shrunk), a licence key
// typed for each buyer, or the shop's own link.
export function ListingForm({ lang, sellerId, categories, t }: Props) {
  const router = useRouter();
  const l = t.listings;
  const d = t.digital;
  const [digital, setDigital] = useState(false);
  const [kind, setKind] = useState<DigitalKind>("file");
  const [madeToOrder, setMadeToOrder] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ text: string; code: string } | null>(null);

  return (
    <form
      className="space-y-4"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const body = listingRequest(form);
        if (!body) return;
        const file = body.digital_delivery === "file" ? form.get("digital_file") : null;
        if (body.digital_delivery === "file") {
          // Checked before anything is made: the API checks it again, and its type from its bytes.
          const refused = file instanceof File ? digitalFileProblem(file) : "digital_file_empty";
          if (refused) return setProblem({ text: apiErrorText(t, refused), code: refused });
        }
        // The fields as JSON beside the photos, one multipart form.
        const upload = new FormData();
        upload.set("listing", JSON.stringify(body));
        for (const photo of form.getAll("photos")) upload.append("photos", photo);
        setBusy(true);
        setProblem(null);
        const sent = await sendForm(`/api/v1/seller/${encodeURIComponent(sellerId)}/listings?lang=${lang}`, await withShrunkPhotos(upload));
        const made = sent.body as { product_id?: string } | null;
        if (!sent.ok || !made?.product_id) {
          setBusy(false);
          const code = errorCode(sent.body ?? { error: { code: "unknown" } });
          return setProblem({ text: apiErrorText(t, code), code });
        }
        const page = `/${lang}/seller/${sellerId}/listings/${made.product_id}?created=1`;
        if (file instanceof File) {
          // The file the listing sells: it goes on sale once this is in.
          const parts = new FormData();
          parts.set("file", file);
          const kept = await sendForm(`/api/v1/seller/${encodeURIComponent(sellerId)}/listings/${encodeURIComponent(made.product_id)}/digital-file?lang=${lang}`, parts);
          if (!kept.ok) {
            // The listing exists: its page says why the file was refused and takes it again.
            router.push(`${page}&file=${encodeURIComponent(errorCode(kept.body ?? { error: { code: "unknown" } }))}`);
            return;
          }
        }
        router.push(page);
      }}
    >
      <fieldset className={step}>
        <legend className="px-1 text-lg font-bold">{d.whatSelling}</legend>
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="selling" value="carried" checked={!digital} onChange={() => setDigital(false)} className="h-5 w-5" />{d.carried}</label>
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="selling" value="digital" checked={digital} onChange={() => setDigital(true)} className="h-5 w-5" />{d.digital}</label>
        {digital ? <p className="text-sm text-slate">{d.digitalLead}</p> : null}
      </fieldset>

      <fieldset className={step}>
        <legend className="px-1 text-lg font-bold">{l.stepPhotos}</legend>
        <input name="photos" type="file" accept="image/jpeg,image/png,image/webp" multiple required aria-label={l.photos} className={fileInput} />
        <p className="text-sm text-slate">{l.photosHint}</p>
      </fieldset>

      <fieldset className={step}>
        <legend className="px-1 text-lg font-bold">{l.stepWhat}</legend>
        <label className="block space-y-1"><span className="text-sm font-semibold">{l.titleEn}</span><input name="title_en" lang="en" required minLength={2} maxLength={200} className={field} /></label>
        <label className="block space-y-1">
          <span className="text-sm font-semibold">{l.category}</span>
          <select name="category_id" required defaultValue="" className={field}>
            <option value="" disabled>{l.chooseCategory}</option>
            {categories.map((category) => <option key={category.id} value={category.id}>{category.label}</option>)}
          </select>
        </label>
        <div className="grid gap-3 sm:grid-cols-2">
          {digital ? null : (
            <label className="block space-y-1">
              <span className="text-sm font-semibold">{l.condition}</span>
              <select name="condition" defaultValue="new" className={field}>
                {LISTING_CONDITIONS.map((condition) => <option key={condition} value={condition}>{t.condition[condition]}</option>)}
              </select>
            </label>
          )}
          <label className="flex min-h-12 items-center gap-3 self-end"><input type="checkbox" name="handmade" className="h-5 w-5" />{l.handmade}</label>
        </div>
        <label className="block space-y-1"><span className="text-sm font-semibold">{l.descriptionEn}</span><textarea name="description_en" lang="en" required maxLength={5000} rows={4} className={box} /></label>
        <details className="space-y-3">
          <summary className="inline-flex min-h-12 cursor-pointer items-center font-semibold underline">{l.titleAm}</summary>
          <label className="block space-y-1"><span className="text-sm font-semibold">{l.titleAm}</span><input name="title_am" lang="am" maxLength={200} className={field} /></label>
          <label className="block space-y-1"><span className="text-sm font-semibold">{l.descriptionAm}</span><textarea name="description_am" lang="am" maxLength={5000} rows={3} className={box} /></label>
        </details>
      </fieldset>

      <fieldset className={step}>
        <legend className="px-1 text-lg font-bold">{digital ? d.stepPrice : l.stepPrice}</legend>
        <label className="block space-y-1"><span className="text-sm font-semibold">{l.price}</span><input name="price" type="number" required min={1} step="0.01" inputMode="decimal" className={field} /></label>
        {digital ? null : (
          <>
            <fieldset className="space-y-1">
              <legend className="text-sm font-semibold">{l.howSold}</legend>
              <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="stock" checked={!madeToOrder} onChange={() => setMadeToOrder(false)} className="h-5 w-5" />{l.fromStock}</label>
              <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="made_to_order" checked={madeToOrder} onChange={() => setMadeToOrder(true)} className="h-5 w-5" />{l.madeToOrder}</label>
            </fieldset>
            {madeToOrder ? (
              <>
                <label className="block space-y-1"><span className="text-sm font-semibold">{l.madeToOrderDays}</span><input name="days" type="number" required min={1} max={MADE_TO_ORDER_MAX_DAYS} step={1} inputMode="numeric" className={field} /></label>
                <p className="text-sm text-slate">{l.madeToOrderLead}</p>
              </>
            ) : (
              <label className="block space-y-1"><span className="text-sm font-semibold">{l.quantity}</span><input name="quantity" type="number" required min={1} step={1} inputMode="numeric" className={field} /></label>
            )}
          </>
        )}
      </fieldset>

      {digital ? (
        <fieldset className={step}>
          <legend className="px-1 text-lg font-bold">{d.stepGets}</legend>
          <fieldset className="space-y-1">
            <legend className="text-sm font-semibold">{d.kind}</legend>
            {DIGITAL_KINDS.map((value) => (
              <label key={value} className="flex min-h-12 items-start gap-3 py-1">
                <input type="radio" name="digital_kind" value={value} checked={kind === value} onChange={() => setKind(value)} className="mt-1 h-5 w-5 shrink-0" />
                <span>
                  <span className="block font-semibold">{d[`kind_${value}`]}</span>
                  <span className="block text-sm text-slate">{value === "file" ? fill(d.kind_fileHint, { mb: DIGITAL_FILE_MAX_BYTES / 1_000_000 }) : d[`kind_${value}Hint`]}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {kind === "file" ? (
            <label className="block space-y-1">
              <span className="text-sm font-semibold">{d.file}</span>
              <input name="digital_file" type="file" required accept={DIGITAL_FILE_ACCEPT} className={fileInput} />
            </label>
          ) : null}
          {kind === "link" ? (
            <label className="block space-y-1">
              <span className="text-sm font-semibold">{d.link}</span>
              <input name="digital_link" type="url" required maxLength={500} pattern="https://.+" inputMode="url" autoComplete="off" placeholder="https://" className={field} />
            </label>
          ) : null}
          <p className="text-sm text-slate">{d.software}</p>
          <DigitalSteps t={d} />
        </fieldset>
      ) : (
        <fieldset className={step}>
          <legend className="px-1 text-lg font-bold">{l.stepDelivery}</legend>
          <p className="text-sm text-slate">{l.deliveryLead}</p>
          <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="collection" defaultChecked className="h-5 w-5" />{l.collection}</label>
          <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="rider" className="h-5 w-5" />{l.rider}</label>
          <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="courier" className="h-5 w-5" />{l.courier}</label>
          <label className="block space-y-1"><span className="text-sm font-semibold">{l.warrantyMonths}</span><input name="warranty_months" type="number" min={0} max={120} step={1} defaultValue={0} inputMode="numeric" className={field} /></label>
        </fieldset>
      )}

      <section aria-labelledby="banned-title" className="space-y-2 rounded-card border border-clay bg-white p-4">
        <h2 id="banned-title" className="font-bold">{l.bannedTitle}</h2>
        <ul className="list-disc space-y-1 pl-5 text-sm">
          {BANNED.map((key) => <li key={key}>{t.banned[key]}</li>)}
        </ul>
        <p className="text-sm"><Link href={`/${lang}/banned-items`} className="inline-flex min-h-12 items-center font-semibold underline">{l.bannedLink}</Link></p>
        <label className="flex items-start gap-3 py-2"><input type="checkbox" name="banned" required className="mt-1 h-5 w-5 shrink-0" />{l.bannedConfirm}</label>
      </section>

      <button type="submit" disabled={busy} className="min-h-12 w-full rounded-card bg-highland px-5 font-bold text-white disabled:opacity-60 sm:w-auto">{busy ? (digital && kind === "file" ? d.uploading : l.publishing) : l.publish}</button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
