"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { browserApi, errorCode, isConnectionProblem, NETWORK_FAILED, sendForm, sessionMark } from "@/lib/api/browser";
import { DIGITAL_FILE_ACCEPT, DIGITAL_FILE_MAX_BYTES, DIGITAL_KINDS, type DigitalKind, digitalFileProblem, isDigitalKind } from "@/lib/digital";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { alreadyMade, LISTING_CONDITIONS, listingRequest, MADE_TO_ORDER_MAX_DAYS, titleSent } from "@/lib/listing";
import { draftOf, dropDraft, isStill, keepDraft, type ListingValues, type Sent, typedIn } from "@/lib/listing-draft";
import { BUTTON, BUTTON_QUIET, CARD, FIELD, FILE, HEADING, LINK } from "@/lib/ui";

import { DigitalSteps } from "../DigitalSteps";
import { Note } from "../Note";
import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";
import { ListingWords } from "./ListingWords";
import { type Photo, PhotoPicker } from "./PhotoPicker";

type Props = {
  lang: Locale;
  sellerId: string;
  /** When the server drew this form. */
  opened: string;
  /** The product this one is made after ("another like this one"), or null. */
  like: string | null;
  photosAtMost: number | undefined;
  categories: { id: string; label: string }[];
  t: Pick<Messages, "listings" | "banned" | "condition" | "apiErrors" | "digital">;
};

const BANNED = ["weapons", "drugs", "counterfeit", "stolen", "pirated", "adult", "wildlife", "other"] as const;

// A shop lists anything legal from its phone, in four short steps (D-114):
// photos, what it is, price and stock (or made to order), delivery. One
// language is enough (D-147). The list of things never sold is shown before the
// button, and the shop confirms it; the API refuses an obviously banned listing
// anyway. The listing goes live at once and is moderated afterwards (P-114-4).
//
// A digital item (D-115) has the same first steps; instead of stock and
// delivery the shop says how the buyer gets it: a file MarkX keeps (sent
// right after the listing is made, as it is, never shrunk), a licence key
// typed for each buyer, or the shop's own link.
//
// Where the connection drops before the answer comes, the listing may be there
// all the same. It is looked for before anything is sent again, so that "Try
// again" does not publish it twice, each with its own stock (D-124).
//
// What was typed stays on the phone until it is published (D-147,
// `lib/listing-draft.ts`): the form begins with it when the page comes back, and
// also knows then that something was sent and not answered. `like` is the product
// this one is made after, `start` its words and numbers.

/** The products this visit has published: none of them is an answer that was lost. */
const published = new Set<string>();

export function ListingForm({ start = {}, ...props }: Props & { start?: ListingValues }) {
  const { lang, sellerId, like, t } = props;
  const l = t.listings;
  const router = useRouter();
  // What the form begins with; a number of its own, so that it is drawn anew.
  const [from, setFrom] = useState<{ round: number; values: ListingValues; sent?: Sent; again: boolean }>({ round: 0, values: start, again: false });
  // One that had arrived, found while the next one was being typed.
  const [arrived, setArrived] = useState<{ id: string; title: string } | null>(null);
  useEffect(() => {
    const draft = draftOf(sellerId, like);
    if (!draft) return;
    let gone = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- what the phone kept is known only here, after the server's page
    setFrom((before) => ({ round: before.round + 1, values: draft.values, sent: draft.sent, again: true }));
    if (draft.sent) {
      // It was sent, and the page went before the answer came: is it there? The form stands
      // meanwhile and knows it too, so that nothing typed in it can make MarkX forget.
      void findSent(sellerId, draft.sent).then((found) => {
        if (gone || !("id" in found) || !found.id) return;
        const now = draftOf(sellerId, like);
        if (now && isStill(now, draft.sent!)) {
          dropDraft(sellerId);
          router.replace(`/${lang}/seller/${sellerId}/listings/${found.id}?created=before`);
          return;
        }
        // The next product stands in the form by now: it stays, and that one is only named.
        if (now?.sent) keepDraft(sellerId, { like: now.like, values: now.values });
        published.add(found.id);
        setArrived({ id: found.id, title: draft.sent!.title });
      });
    }
    return () => {
      gone = true;
    };
  }, [sellerId, like, lang, router]);
  // The browser goes back to where the page stood, further down: these words come first.
  const words = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (from.again) words.current?.scrollIntoView({ block: "center" });
  }, [from.again]);
  return (
    <div className="space-y-4">
      <div ref={words} className="empty:hidden">
        {from.again ? (
          <Note tone="ask" role="status" className="space-y-2">
            <p className="font-semibold">{l.draftBack}</p>
            <button
              type="button"
              onClick={() => {
                dropDraft(sellerId);
                setFrom((before) => ({ round: before.round + 1, values: start, again: false }));
              }}
              className={BUTTON_QUIET}
            >
              {l.draftDrop}
            </button>
          </Note>
        ) : null}
      </div>
      {arrived ? (
        <Note tone="good" role="status" className="flex flex-wrap items-center gap-x-3">
          <span className="font-semibold">{fill(l.arrivedOther, { title: arrived.title })}</span>
          <PageLink href={`/${lang}/seller/${sellerId}/listings/${arrived.id}`} className={LINK}>{l.arrivedOpen}</PageLink>
        </Note>
      ) : null}
      <Form key={from.round} {...props} start={from.values} sent={from.sent} settled={arrived !== null} />
    </div>
  );
}

/** The listing that was sent before, null when it never arrived; or why that
 * could not be asked. */
async function findSent(sellerId: string, sent: Sent) {
  const { data, error } = await browserApi.GET("/api/v1/seller/{seller_id}/listings", { params: { path: { seller_id: sellerId }, query: { lang: "en", limit: 20 } } });
  return data ? { id: alreadyMade(data, sent) } : { error };
}

function Form({ lang, sellerId, opened, like, categories, photosAtMost, start, sent, settled, t }: Props & { start: ListingValues; sent?: Sent; settled: boolean }) {
  const router = useRouter();
  const l = t.listings;
  const d = t.digital;
  const [digital, setDigital] = useState(start.selling === "digital");
  const [kind, setKind] = useState<DigitalKind>(isDigitalKind(start.digital_kind) ? start.digital_kind : "file");
  const [madeToOrder, setMadeToOrder] = useState(start.sold === "made_to_order");
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [reading, setReading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ text: string; code: string } | null>(null);
  const lost = useRef<Sent | undefined>(sent);
  // What was sent has been found, and this is the next product.
  useEffect(() => {
    if (settled) lost.current = undefined;
  }, [settled]);
  const typed = useRef<ListingValues>(start);
  const over = useRef(false);
  const session = useRef<string | undefined>(undefined);
  useEffect(() => {
    session.current = sessionMark();
  }, []);
  const seller = encodeURIComponent(sellerId);
  const on = (value: string | undefined, else_: boolean) => (value === undefined ? else_ : value === "on");
  /** Kept at once with every letter: nobody knows when the phone takes the page away. */
  const keep = (form: HTMLFormElement) => {
    // Not after it is published, and not once somebody has signed out in another tab.
    if (over.current || !session.current || sessionMark() !== session.current) return;
    typed.current = typedIn(form, typed.current);
    keepDraft(sellerId, { like, values: typed.current, sent: lost.current });
  };

  return (
    <form
      className="space-y-4"
      onInput={(event) => keep(event.currentTarget)}
      onSubmit={async (event) => {
        event.preventDefault();
        const element = event.currentTarget;
        const form = new FormData(element);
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
        for (const photo of photos) upload.append("photos", photo.file, photo.file.name);
        const failed = (error: unknown) => {
          setBusy(false);
          const code = errorCode(error ?? { error: { code: "unknown" } });
          setProblem({ text: apiErrorText(t, code), code });
          return code;
        };
        setBusy(true);
        setProblem(null);
        let productId: string | null = null;
        if (lost.current) {
          const before = await findSent(sellerId, lost.current);
          if ("error" in before) return void failed(before.error);
          productId = before.id;
        }
        const arrived = productId !== null;
        if (!productId) {
          // Written down before it goes: the page may be gone when the answer comes.
          lost.current = { title: titleSent(body), price_santim: body.price_santim, opened, known: [...published] };
          keep(element);
          const answer = await sendForm(`/api/v1/seller/${seller}/listings?lang=${lang}`, upload);
          productId = (answer.body as { product_id?: string } | null)?.product_id ?? null;
          if (!answer.ok || !productId) {
            // "Done" without the rest of the answer is an answer that was lost too.
            if (!isConnectionProblem(failed(answer.ok ? { error: { code: NETWORK_FAILED } } : answer.body))) {
              lost.current = undefined;
              keep(element);
            }
            return;
          }
        }
        published.add(productId);
        over.current = true;
        dropDraft(sellerId);
        const page = `/${lang}/seller/${sellerId}/listings/${productId}?created=${arrived ? "before" : "1"}`;
        if (file instanceof File) {
          // The file the listing sells: it goes on sale once this is in.
          const parts = new FormData();
          parts.set("file", file);
          const kept = await sendForm(`/api/v1/seller/${seller}/listings/${encodeURIComponent(productId)}/digital-file?lang=${lang}`, parts);
          if (!kept.ok) {
            // The listing exists: its page says why the file was refused and takes it again.
            router.push(`${page}&file=${encodeURIComponent(errorCode(kept.body ?? { error: { code: "unknown" } }))}`);
            return;
          }
        }
        router.push(page);
      }}
    >
      <fieldset className={`${CARD} space-y-3 p-4`}>
        <legend className={HEADING}>{d.whatSelling}</legend>
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="selling" value="carried" checked={!digital} onChange={() => setDigital(false)} className="h-5 w-5" />{d.carried}</label>
        <label className="flex min-h-12 items-center gap-3"><input type="radio" name="selling" value="digital" checked={digital} onChange={() => setDigital(true)} className="h-5 w-5" />{d.digital}</label>
        {digital ? <p className="text-sm text-slate">{d.digitalLead}</p> : null}
      </fieldset>

      <fieldset className={`${CARD} space-y-3 p-4`}>
        <legend className={HEADING}>{l.stepPhotos}</legend>
        <PhotoPicker photos={photos} onChange={setPhotos} onReading={setReading} most={photosAtMost} t={t} />
      </fieldset>

      <fieldset className={`${CARD} space-y-3 p-4`}>
        <legend className={HEADING}>{l.stepWhat}</legend>
        <ListingWords lang={lang} start={start} t={t}>
        <label className="block space-y-1">
          <span className="text-sm font-semibold">{l.category}</span>
          <select name="category_id" required defaultValue={categories.some((one) => one.id === start.category_id) ? start.category_id : ""} className={FIELD}>
            <option value="" disabled>{l.chooseCategory}</option>
            {categories.map((category) => <option key={category.id} value={category.id}>{category.label}</option>)}
          </select>
        </label>
        <div className="grid gap-3 sm:grid-cols-2">
          {digital ? null : (
            <label className="block space-y-1">
              <span className="text-sm font-semibold">{l.condition}</span>
              <select name="condition" defaultValue={start.condition ?? "new"} className={FIELD}>
                {LISTING_CONDITIONS.map((condition) => <option key={condition} value={condition}>{t.condition[condition]}</option>)}
              </select>
            </label>
          )}
          <label className="flex min-h-12 items-center gap-3 self-end"><input type="checkbox" name="handmade" defaultChecked={start.handmade === "on"} className="h-5 w-5" />{l.handmade}</label>
        </div>
        </ListingWords>
      </fieldset>

      <fieldset className={`${CARD} space-y-3 p-4`}>
        <legend className={HEADING}>{digital ? d.stepPrice : l.stepPrice}</legend>
        <label className="block space-y-1"><span className="text-sm font-semibold">{l.price}</span><input name="price" type="number" required min={1} step="0.01" inputMode="decimal" defaultValue={start.price} className={FIELD} /></label>
        {digital ? null : (
          <>
            <fieldset className="space-y-1">
              <legend className="text-sm font-semibold">{l.howSold}</legend>
              <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="stock" checked={!madeToOrder} onChange={() => setMadeToOrder(false)} className="h-5 w-5" />{l.fromStock}</label>
              <label className="flex min-h-12 items-center gap-3"><input type="radio" name="sold" value="made_to_order" checked={madeToOrder} onChange={() => setMadeToOrder(true)} className="h-5 w-5" />{l.madeToOrder}</label>
            </fieldset>
            {madeToOrder ? (
              <>
                <label className="block space-y-1"><span className="text-sm font-semibold">{l.madeToOrderDays}</span><input name="days" type="number" required min={1} max={MADE_TO_ORDER_MAX_DAYS} step={1} inputMode="numeric" defaultValue={start.days} className={FIELD} /></label>
                <p className="text-sm text-slate">{l.madeToOrderLead}</p>
              </>
            ) : (
              <label className="block space-y-1"><span className="text-sm font-semibold">{l.quantity}</span><input name="quantity" type="number" required min={1} step={1} inputMode="numeric" defaultValue={start.quantity} className={FIELD} /></label>
            )}
          </>
        )}
      </fieldset>

      {digital ? (
        <fieldset className={`${CARD} space-y-3 p-4`}>
          <legend className={HEADING}>{d.stepGets}</legend>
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
              <input name="digital_file" type="file" required accept={DIGITAL_FILE_ACCEPT} className={FILE} />
            </label>
          ) : null}
          {kind === "link" ? (
            <label className="block space-y-1">
              <span className="text-sm font-semibold">{d.link}</span>
              <input name="digital_link" type="url" required maxLength={500} pattern="https://.+" inputMode="url" autoComplete="off" placeholder="https://" className={FIELD} />
            </label>
          ) : null}
          <p className="text-sm text-slate">{d.software}</p>
          <DigitalSteps t={d} />
        </fieldset>
      ) : (
        <fieldset className={`${CARD} space-y-3 p-4`}>
          <legend className={HEADING}>{l.stepDelivery}</legend>
          <p className="text-sm text-slate">{l.deliveryLead}</p>
          <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="collection" defaultChecked={on(start.collection, true)} className="h-5 w-5" />{l.collection}</label>
          <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="rider" defaultChecked={on(start.rider, false)} className="h-5 w-5" />{l.rider}</label>
          <label className="flex min-h-12 items-center gap-3"><input type="checkbox" name="courier" defaultChecked={on(start.courier, false)} className="h-5 w-5" />{l.courier}</label>
          <label className="block space-y-1"><span className="text-sm font-semibold">{l.warrantyMonths}</span><input name="warranty_months" type="number" min={0} max={120} step={1} defaultValue={start.warranty_months ?? 0} inputMode="numeric" className={FIELD} /></label>
        </fieldset>
      )}

      <Note tone="problem" as="section" aria-labelledby="banned-title" className="space-y-2">
        <h2 id="banned-title" className={HEADING}>{l.bannedTitle}</h2>
        <ul className="list-disc space-y-1 pl-5 text-sm">
          {BANNED.map((key) => <li key={key}>{t.banned[key]}</li>)}
        </ul>
        <p className="text-sm"><PageLink href={`/${lang}/banned-items`} className={LINK}>{l.bannedLink}</PageLink></p>
        <label className="flex min-h-12 items-start gap-3 py-2"><input type="checkbox" name="banned" required className="mt-1 h-5 w-5 shrink-0" />{l.bannedConfirm}</label>
      </Note>

      <button type="submit" disabled={busy || reading} className={`${BUTTON} w-full sm:w-auto`}>{busy ? (digital && kind === "file" ? d.uploading : l.publishing) : l.publish}</button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy || reading} /> : null}
    </form>
  );
}
