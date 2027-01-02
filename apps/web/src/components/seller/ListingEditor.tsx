"use client";

import { type ReactNode, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode, sendForm } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { DIGITAL_FILE_ACCEPT, digitalFileProblem, fileSize } from "@/lib/digital";
import { apiErrorText, fill, type Messages } from "@/lib/i18n";
import type { ListingErrors } from "@/lib/listing-errors";
import { MADE_TO_ORDER_MAX_DAYS } from "@/lib/listing";
import { withShrunkPhoto } from "@/lib/shrink-photo";
import { corrected, given } from "@/lib/words-lang";
import { BUTTON, BUTTON_DANGER, CARD, FIELD, FILE, HEADING, LINK } from "@/lib/ui";
import type { Unit } from "@/lib/units";

import { AskFirst } from "../AskFirst";
import { DigitalSteps } from "../DigitalSteps";
import { DoneLine } from "../DoneLine";
import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";
import { ListingWords } from "./ListingWords";
import { SizesEditor } from "./SizesEditor";
import { SoldBy } from "./SoldBy";

type Listing = components["schemas"]["SellerListingDetailOut"];
type T = Pick<Messages, "listings" | "digital" | "sizes" | "units"> & { apiErrors: ListingErrors };
type Result = { ok: boolean; body?: unknown };

// Green for every positive step, red only for what takes something away (D-113).

/** One action on the listing: runs it, shows the API's refusal in words, refreshes on success. */
function Action({ t, run, label, children, done }: { t: T; run: (form: FormData) => Promise<Result>; label: string; children: ReactNode; done?: string }) {
  const { busy, act } = useActing();
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        const element = event.currentTarget;
        const form = new FormData(element);
        void act(async () => {
          setMessage(null);
          const { ok, body } = await run(form);
          const code = ok ? "" : errorCode(body ?? { error: { code: "unknown" } });
          setMessage({ ok, text: ok ? (done ?? t.listings.saved) : apiErrorText(t, code), code });
          // A file that was sent is not sent again by the next tap.
          if (ok && element.querySelector("input[type=file]")) element.reset();
          return ok;
        });
      }}
    >
      {children}
      <button type="submit" disabled={busy} className={BUTTON}>{label}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}

/** Which colour a photo shows: kept with the choice itself. */
function PhotoColour({ path, now, colours, name, lang, t }: { path: { seller_id: string; product_id: string; image_id: string }; now: string; colours: [string, string][]; name: string; lang: "am" | "en"; t: T }) {
  const { busy, act } = useActing();
  const [problem, setProblem] = useState("");
  return (
    <label className="block space-y-1 text-sm">
      <span className="block">{t.sizes.photoColour}<span className="sr-only"> ({name})</span></span>
      <select
        value={colours.some(([word]) => word === now) ? now : ""}
        disabled={busy}
        onChange={(event) => {
          const colour = event.target.value || null;
          void act(async () => {
            const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/listings/{product_id}/photos/{image_id}/colour", { params: { path, query: { lang } }, body: { colour } });
            setProblem(error ? errorCode(error) : "");
            return !error;
          });
        }}
        className={FIELD}
      >
        <option value="">{t.sizes.photoAny}</option>
        {colours.map(([word, said]) => <option key={word} value={word}>{said}</option>)}
      </select>
      {problem ? <span role="alert" className="block font-semibold text-clay">{apiErrorText(t, problem)}</span> : null}
    </label>
  );
}

// The shop changes its own listing (D-114): the words, the handmade mark and
// "made to order"; adds or removes photos (never the last one, D-113); or
// ends it. Price, stock and delivery are the offer's, changed on the offers
// list like any offer. A digital item (D-115) shows what its buyers get: the
// file (added or replaced here, as it is, never shrunk) or the shop's link.
// Of a shop that does not trade (`trades`) the API takes no change: then only
// what there is stands here.
export function ListingEditor({ lang, sellerId, listing, trades, t }: { lang: "am" | "en"; sellerId: string; listing: Listing; trades: boolean; t: T }) {
  const l = t.listings;
  const d = t.digital;
  const digital = listing.digital_delivery ?? null;
  const [madeToOrder, setMadeToOrder] = useState(listing.made_to_order_days !== null);
  const path = { seller_id: sellerId, product_id: listing.product_id };
  const ended = listing.status !== "approved" || listing.offer_status === "removed";
  const open = trades && !ended;
  const photos = listing.photos;
  // The colours that it comes in, to say which one a photo shows (D-209).
  const at = (listing.differs_in ?? []).findIndex((way) => way.kind === "colour");
  const colours = at < 0 ? [] : [...new Map((listing.choices ?? []).map((one) => [one.kept?.[at] ?? "", one.words[at] ?? ""])).entries()];
  const title = given(listing.title_en, listing.title_am, lang);
  const words = given(listing.description_en, listing.description_am, lang);
  const { busy, act } = useActing();
  // The photo that is asked about before it is taken away for good; null
  // until the first question, "" after a "no": the button that asked comes
  // back then, and the keyboard with it.
  const [asking, setAsking] = useState<string | null>(null);
  const [refused, setRefused] = useState("");
  const [removed, setRemoved] = useState(0);
  const removePhoto = (photo: string) => act(async () => {
    setRefused("");
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/listings/{product_id}/photos/{image_id}/remove", { params: { path: { ...path, image_id: photo }, query: { lang } } });
    if (error) setRefused(errorCode(error));
    else {
      setAsking(null);
      setRemoved((count) => count + 1);
    }
    return !error;
  });
  // The same question before the listing ends: null until it is asked for the
  // first time, "no" after a "no".
  const [ending, setEnding] = useState<"asked" | "no" | "done" | null>(null);
  const [endRefused, setEndRefused] = useState("");
  const end = () => act(async () => {
    setEndRefused("");
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/listings/{product_id}/end", { params: { path, query: { lang } } });
    if (error) setEndRefused(errorCode(error));
    else setEnding("done");
    return !error;
  });

  return (
    <div className="space-y-6">
      <section aria-labelledby="listing-photos" className={`${CARD} space-y-3 p-4`}>
        <h2 id="listing-photos" className={HEADING}>{l.photos}</h2>
        {removed ? <DoneLine key={removed} words={l.photoRemoved} /> : null}
        <ul className="flex flex-wrap gap-3">
          {photos.map((photo, index) => (
            <li key={photo.id} className={asking === photo.id ? "w-full space-y-2" : "w-28 space-y-2"}>
              <div className="flex h-28 w-28 items-center justify-center overflow-hidden rounded-card border border-line bg-white">
                {photo.thumb_url ? (
                  // eslint-disable-next-line @next/next/no-img-element -- a thumbnail within 320 px and 30 KB (D-062)
                  <img src={photo.thumb_url} alt={`${listing.title} ${index + 1}`} className="h-full w-full object-contain" />
                ) : (
                  <span className="p-2 text-center text-xs text-slate">{l.photoProcessing}</span>
                )}
              </div>
              {open && colours.length ? <PhotoColour path={{ ...path, image_id: photo.id }} now={photo.colour ?? ""} colours={colours} name={`${listing.title} ${index + 1}`} lang={lang} t={t} /> : null}
              {!open || photos.length < 2 ? null : asking === photo.id ? (
                <>
                  <AskFirst ask={l.removePhotoAsk} yes={l.removePhotoYes} no={l.removePhotoNo} busy={busy} onYes={() => void removePhoto(photo.id)} onNo={() => setAsking("")} />
                  {refused ? <ProblemNotice code={refused} text={apiErrorText(t, refused)} retry={() => void removePhoto(photo.id)} busy={busy} /> : null}
                </>
              ) : (
                <button
                  type="button"
                  autoFocus={asking === ""}
                  disabled={busy}
                  onClick={() => {
                    setRefused("");
                    setAsking(photo.id);
                  }}
                  className={`${BUTTON_DANGER} w-full`}
                >
                  {l.removePhoto}
                </button>
              )}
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
            <input name="file" type="file" required accept="image/jpeg,image/png,image/webp" aria-label={l.addPhoto} className={FILE} />
          </Action>
        ) : null}
      </section>

      {open && !digital ? <SizesEditor lang={lang} sellerId={sellerId} listing={listing} t={t} /> : null}

      {digital ? (
        <section aria-labelledby="listing-digital" className={`${CARD} space-y-3 p-4`}>
          <h2 id="listing-digital" className={HEADING}>{d.editTitle}</h2>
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
              <input name="digital_file" type="file" required accept={DIGITAL_FILE_ACCEPT} aria-label={listing.digital_file ? d.fileReplace : d.fileAdd} className={FILE} />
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
              <input name="link" type="url" required maxLength={500} pattern="https://.+" inputMode="url" autoComplete="off" defaultValue={listing.digital_link ?? ""} aria-label={d.link} className={FIELD} />
            </Action>
          ) : null}
          {digital !== "key" && (listing.digital_file || listing.digital_link) ? <p className="text-sm text-slate">{d.replaceNote}</p> : null}
          {digital === "key" ? <p className="text-sm">{d.keyNote}</p> : null}
          <DigitalSteps t={d} />
        </section>
      ) : null}

      {open ? (
        <section aria-labelledby="listing-words" className={`${CARD} space-y-3 p-4`}>
          <h2 id="listing-words" className={HEADING}>{l.words}</h2>
          <Action
            t={t}
            label={l.save}
            run={async (form) => {
              const text = (name: string) => String(form.get(name) ?? "").trim();
              const sent = {
                title: corrected({ en: listing.title_en, am: listing.title_am }, { en: text("title_en"), am: text("title_am") }, lang),
                words: corrected({ en: listing.description_en, am: listing.description_am }, { en: text("description_en"), am: text("description_am") }, lang),
              };
              const { error } = await browserApi.PATCH("/api/v1/seller/{seller_id}/listings/{product_id}", {
                params: { path, query: { lang } },
                body: {
                  ...(sent.title.en === undefined ? {} : { title_en: sent.title.en }),
                  ...(sent.title.am === undefined ? {} : { title_am: sent.title.am }),
                  ...(sent.words.en === undefined ? {} : { description_en: sent.words.en }),
                  ...(sent.words.am === undefined ? {} : { description_am: sent.words.am }),
                  handmade: form.get("handmade") === "on",
                  made_to_order_days: madeToOrder ? Number(text("days")) : null,
                  ...(digital ? {} : { unit: text("unit") as Unit }),
                },
              });
              return { ok: !error, body: error };
            }}
          >
            {/* Drawn anew after "Save": where the two languages differ, both stand in sight. */}
            <ListingWords key={[listing.title_en, listing.title_am, listing.description_en, listing.description_am].join("\n")} lang={lang} start={{ title_en: title.en, title_am: title.am, description_en: words.en, description_am: words.am }} t={t} />
            <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="handmade" defaultChecked={listing.handmade} className="h-5 w-5" />{l.handmade}</label>
            {digital ? null : <SoldBy key={listing.unit} unit={listing.unit} label={l.soldBy} hint={l.soldByHint} units={t.units} />}
            {digital ? null : (
              // A digital item is never made to order (D-115).
              <fieldset className="space-y-1">
                <legend className="text-sm font-semibold">{l.howSold}</legend>
                <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="stock" checked={!madeToOrder} onChange={() => setMadeToOrder(false)} className="h-5 w-5" />{l.stockModeNow}</label>
                <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="made_to_order" checked={madeToOrder} onChange={() => setMadeToOrder(true)} className="h-5 w-5" />{l.madeToOrder}</label>
              </fieldset>
            )}
            {madeToOrder && !digital ? (
              <label className="block space-y-1"><span className="text-sm font-semibold">{l.madeToOrderDays}</span><input name="days" type="number" required min={1} max={MADE_TO_ORDER_MAX_DAYS} step={1} inputMode="numeric" defaultValue={listing.made_to_order_days ?? undefined} className={FIELD} /></label>
            ) : null}
          </Action>
        </section>
      ) : ending === "done" ? (
        <DoneLine words={l.endedNote} className={`${CARD} p-4 font-semibold`} />
      ) : ended ? (
        <p role="status" className={`${CARD} p-4 font-semibold`}>{l.endedNote}</p>
      ) : null}

      {open ? (
        <section aria-labelledby="listing-offer" className={`${CARD} space-y-2 p-4`}>
          <h2 id="listing-offer" className={HEADING}>{l.priceAndStock}</h2>
          <p className="text-sm text-slate">{digital ? d.noStock : l.priceAndStockLead}</p>
          <PageLink href={`/${lang}/seller/${sellerId}/offers`} className={LINK}>{l.openOffers}</PageLink>
        </section>
      ) : null}

      {open ? (
        <section aria-labelledby="listing-end" className={`${CARD} space-y-2 p-4`}>
          <h2 id="listing-end" className={HEADING}>{l.end}</h2>
          <p className="text-sm text-slate">{l.endLead}</p>
          {ending === "asked" ? (
            <AskFirst ask={l.endAsk} yes={l.endYes} no={l.removePhotoNo} busy={busy} onYes={() => void end()} onNo={() => setEnding("no")} />
          ) : (
            <button type="button" autoFocus={ending === "no"} disabled={busy} onClick={() => setEnding("asked")} className={BUTTON_DANGER}>{l.end}</button>
          )}
          {endRefused ? <ProblemNotice code={endRefused} text={apiErrorText(t, endRefused)} retry={() => void end()} busy={busy} /> : null}
        </section>
      ) : null}
    </div>
  );
}
