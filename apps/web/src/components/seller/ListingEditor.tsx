"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { browserApi, errorCode, sendForm } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { DIGITAL_FILE_ACCEPT, digitalFileProblem, fileSize } from "@/lib/digital";
import { apiErrorText, fill, type Messages } from "@/lib/i18n";
import { MADE_TO_ORDER_MAX_DAYS } from "@/lib/listing";
import { withShrunkPhoto } from "@/lib/shrink-photo";

import { DigitalSteps } from "../DigitalSteps";
import { ProblemNotice } from "../Resilience";

type Listing = components["schemas"]["SellerListingDetailOut"];
type T = Pick<Messages, "listings" | "apiErrors" | "digital">;
type Result = { ok: boolean; body?: unknown };

const field = "min-h-12 w-full rounded-card border border-line bg-white px-3";
const box = "w-full rounded-card border border-line bg-white p-3";
// Green for every positive step, red only for what takes something away (D-113).
const button = "min-h-12 rounded-card bg-highland px-5 font-bold text-white disabled:opacity-60";
const dangerButton = "min-h-12 rounded-card bg-clay px-5 font-bold text-white disabled:opacity-60";

/** One action on the listing: runs it, shows the API's refusal in words, refreshes on success. */
function Action({ t, run, label, danger = false, children, done }: { t: T; run: (form: FormData) => Promise<Result>; label: string; danger?: boolean; children?: ReactNode; done?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        setBusy(true);
        setMessage(null);
        const result = await run(form);
        setBusy(false);
        if (!result.ok) {
          const code = errorCode(result.body ?? { error: { code: "unknown" } });
          setMessage({ ok: false, text: apiErrorText(t, code), code });
          return;
        }
        setMessage({ ok: true, text: done ?? t.listings.saved, code: "" });
        router.refresh();
      }}
    >
      {children}
      <button type="submit" disabled={busy} className={danger ? dangerButton : button}>{label}</button>
      {message?.ok ? <p role="status" className="font-semibold text-highland">{message.text}</p> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}

// The shop changes its own listing (D-114): the words, the handmade mark and
// "made to order"; adds or removes photos (never the last one, D-113); or
// ends it. Price, stock and delivery are the offer's, changed on the offers
// list like any offer. A digital item (D-115) shows what its buyers get: the
// file (added or replaced here, as it is, never shrunk) or the shop's link.
export function ListingEditor({ lang, sellerId, listing, t }: { lang: "am" | "en"; sellerId: string; listing: Listing; t: T }) {
  const l = t.listings;
  const d = t.digital;
  const digital = listing.digital_delivery ?? null;
  const [madeToOrder, setMadeToOrder] = useState(listing.made_to_order_days !== null);
  const path = { seller_id: sellerId, product_id: listing.product_id };
  const open = listing.status === "approved" && listing.offer_status !== "removed";
  const photos = listing.photos;

  return (
    <div className="space-y-6">
      <section aria-labelledby="listing-photos" className="space-y-3 rounded-card border border-line bg-white p-4">
        <h2 id="listing-photos" className="text-lg font-bold">{l.photos}</h2>
        <ul className="flex flex-wrap gap-3">
          {photos.map((photo, index) => (
            <li key={photo.id} className="w-28 space-y-2">
              <div className="flex h-28 w-28 items-center justify-center overflow-hidden rounded-card border border-line bg-white">
                {photo.thumb_url ? (
                  // eslint-disable-next-line @next/next/no-img-element -- a thumbnail within 320 px and 30 KB (D-062)
                  <img src={photo.thumb_url} alt={`${listing.title} ${index + 1}`} className="h-full w-full object-contain" />
                ) : (
                  <span className="p-2 text-center text-xs text-slate">{l.photoProcessing}</span>
                )}
              </div>
              {open && photos.length > 1 ? (
                <Action
                  t={t}
                  danger
                  label={l.removePhoto}
                  run={async () => {
                    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/listings/{product_id}/photos/{image_id}/remove", {
                      params: { path: { ...path, image_id: photo.id }, query: { lang } },
                    });
                    return { ok: !error, body: error };
                  }}
                />
              ) : null}
            </li>
          ))}
        </ul>
        {open ? (
          <Action
            t={t}
            label={l.addPhoto}
            run={async (form) => {
              const upload = new FormData();
              const file = form.get("file");
              if (file) upload.set("file", file);
              return sendForm(`/api/v1/seller/${encodeURIComponent(sellerId)}/listings/${encodeURIComponent(listing.product_id)}/photos`, await withShrunkPhoto(upload));
            }}
          >
            <input name="file" type="file" required accept="image/jpeg,image/png,image/webp" aria-label={l.addPhoto} className="block w-full max-w-full text-sm file:mr-3 file:min-h-12 file:rounded-card file:border file:border-highland file:bg-white file:px-4 file:font-semibold" />
          </Action>
        ) : null}
      </section>

      {digital ? (
        <section aria-labelledby="listing-digital" className="space-y-3 rounded-card border border-line bg-white p-4">
          <h2 id="listing-digital" className="text-lg font-bold">{d.editTitle}</h2>
          <p className="font-semibold text-pine">{d[`badge_${digital}`]}</p>
          {digital === "file" ? (
            listing.digital_file ? (
              <p className="break-words">{fill(d.fileNow, { name: listing.digital_file.file_name, size: fileSize(listing.digital_file.size_bytes) })}</p>
            ) : (
              <p role="status" className="font-semibold text-clay">{d.fileMissing}</p>
            )
          ) : null}
          {digital === "file" && open ? (
            <Action
              t={t}
              label={listing.digital_file ? d.fileReplace : d.fileAdd}
              done={d.fileSaved}
              run={async (form) => {
                const file = form.get("digital_file");
                const refused = file instanceof File ? digitalFileProblem(file) : "digital_file_empty";
                if (refused || !(file instanceof File)) return { ok: false, body: { error: { code: refused ?? "digital_file_empty" } } };
                const upload = new FormData();
                upload.set("file", file);
                // Sent as it is: the buyer gets exactly this file.
                return sendForm(`/api/v1/seller/${encodeURIComponent(sellerId)}/listings/${encodeURIComponent(listing.product_id)}/digital-file?lang=${lang}`, upload);
              }}
            >
              <input name="digital_file" type="file" required accept={DIGITAL_FILE_ACCEPT} aria-label={listing.digital_file ? d.fileReplace : d.fileAdd} className="block w-full max-w-full text-sm file:mr-3 file:min-h-12 file:rounded-card file:border file:border-highland file:bg-white file:px-4 file:font-semibold" />
              <p className="text-sm text-slate">{fill(d.kind_fileHint, { mb: 20 })} {d.software}</p>
            </Action>
          ) : null}
          {digital === "link" ? (
            <>
              <p className="text-sm">{d.linkNow}</p>
              <p className="break-all rounded-card border border-line p-2 font-mono text-sm">{listing.digital_link}</p>
            </>
          ) : null}
          {digital === "link" && open ? (
            <Action
              t={t}
              label={d.linkChange}
              done={d.linkSaved}
              run={async (form) => {
                const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/listings/{product_id}/digital-link", {
                  params: { path, query: { lang } },
                  body: { link: String(form.get("link") ?? "").trim() },
                });
                return { ok: !error, body: error };
              }}
            >
              <input name="link" type="url" required maxLength={500} pattern="https://.+" inputMode="url" autoComplete="off" defaultValue={listing.digital_link ?? ""} aria-label={d.link} className={field} />
            </Action>
          ) : null}
          {digital !== "key" && (listing.digital_file || listing.digital_link) ? <p className="text-sm text-slate">{d.replaceNote}</p> : null}
          {digital === "key" ? <p className="text-sm">{d.keyNote}</p> : null}
          <DigitalSteps t={d} />
        </section>
      ) : null}

      {open ? (
        <section aria-labelledby="listing-words" className="space-y-3 rounded-card border border-line bg-white p-4">
          <h2 id="listing-words" className="text-lg font-bold">{l.words}</h2>
          <Action
            t={t}
            label={l.save}
            run={async (form) => {
              const text = (name: string) => String(form.get(name) ?? "").trim();
              const { error } = await browserApi.PATCH("/api/v1/seller/{seller_id}/listings/{product_id}", {
                params: { path, query: { lang } },
                body: {
                  title_en: text("title_en"),
                  title_am: text("title_am") || null,
                  description_en: text("description_en"),
                  description_am: text("description_am") || null,
                  handmade: form.get("handmade") === "on",
                  made_to_order_days: madeToOrder ? Number(text("days")) : null,
                },
              });
              return { ok: !error, body: error };
            }}
          >
            <label className="block space-y-1"><span className="text-sm font-semibold">{l.titleEn}</span><input name="title_en" lang="en" required minLength={2} maxLength={200} defaultValue={listing.title_en} className={field} /></label>
            <label className="block space-y-1"><span className="text-sm font-semibold">{l.titleAm}</span><input name="title_am" lang="am" maxLength={200} defaultValue={listing.title_am === listing.title_en ? "" : listing.title_am} className={field} /></label>
            <label className="block space-y-1"><span className="text-sm font-semibold">{l.descriptionEn}</span><textarea name="description_en" lang="en" required maxLength={5000} rows={4} defaultValue={listing.description_en} className={box} /></label>
            <label className="block space-y-1"><span className="text-sm font-semibold">{l.descriptionAm}</span><textarea name="description_am" lang="am" maxLength={5000} rows={3} defaultValue={listing.description_am === listing.description_en ? "" : listing.description_am} className={box} /></label>
            <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="handmade" defaultChecked={listing.handmade} className="h-5 w-5" />{l.handmade}</label>
            {digital ? null : (
              // A digital item is never made to order (D-115).
              <fieldset className="space-y-1">
                <legend className="text-sm font-semibold">{l.howSold}</legend>
                <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="stock" checked={!madeToOrder} onChange={() => setMadeToOrder(false)} className="h-5 w-5" />{l.stockModeNow}</label>
                <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="made_to_order" checked={madeToOrder} onChange={() => setMadeToOrder(true)} className="h-5 w-5" />{l.madeToOrder}</label>
              </fieldset>
            )}
            {madeToOrder && !digital ? (
              <label className="block space-y-1"><span className="text-sm font-semibold">{l.madeToOrderDays}</span><input name="days" type="number" required min={1} max={MADE_TO_ORDER_MAX_DAYS} step={1} inputMode="numeric" defaultValue={listing.made_to_order_days ?? undefined} className={field} /></label>
            ) : null}
          </Action>
        </section>
      ) : (
        <p role="status" className="rounded-card border border-line bg-white p-4 font-semibold">{l.endedNote}</p>
      )}

      {open ? (
        <section aria-labelledby="listing-offer" className="space-y-2 rounded-card border border-line bg-white p-4">
          <h2 id="listing-offer" className="text-lg font-bold">{l.priceAndStock}</h2>
          <p className="text-sm text-slate">{digital ? d.noStock : l.priceAndStockLead}</p>
          <a href={`/${lang}/seller/${sellerId}/offers`} className="inline-flex min-h-12 items-center font-semibold underline">{l.openOffers}</a>
        </section>
      ) : null}

      {open ? (
        <section aria-labelledby="listing-end" className="space-y-2 rounded-card border border-line bg-white p-4">
          <h2 id="listing-end" className="text-lg font-bold">{l.end}</h2>
          <p className="text-sm text-slate">{l.endLead}</p>
          <Action
            t={t}
            danger
            label={l.end}
            done={l.endedNote}
            run={async () => {
              const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/listings/{product_id}/end", { params: { path, query: { lang } } });
              return { ok: !error, body: error };
            }}
          />
        </section>
      ) : null}
    </div>
  );
}
