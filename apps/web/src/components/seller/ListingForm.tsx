"use client";

import { useRouter } from "next/navigation";
import { type Dispatch, type SetStateAction, useEffect, useRef, useState } from "react";

import { browserApi, errorCode, NETWORK_FAILED, sendForm, sessionMark } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { DIGITAL_FILE_ACCEPT, DIGITAL_FILE_MAX_BYTES, DIGITAL_KINDS, type DigitalKind, digitalFileProblem, isDigitalKind } from "@/lib/digital";
import { goesKept } from "@/lib/goes";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import type { ListingErrors } from "@/lib/listing-errors";
import { isAsSent, LISTING_CONDITIONS, listingRequest, MADE_TO_ORDER_MAX_DAYS } from "@/lib/listing";
import { draftOf, dropArrived, dropDraft, keepDraft, type ListingValues, typedIn } from "@/lib/listing-draft";
import type { PasteWords } from "@/lib/posts";
import { NO_SIZES, type Sizes, sizesKept } from "@/lib/sizes";
import { BUTTON, BUTTON_QUIET, CARD, FIELD, FILE, HEADING, LINK } from "@/lib/ui";
import type { ListingDigitalWords } from "@/lib/offer-words";
import type { GoesWords } from "@/lib/place-words";
import type { UnitWords } from "@/lib/units";

import { BirrField } from "../BirrField";
import { DigitalSteps } from "../DigitalSteps";
import { Note } from "../Note";
import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";
import { Naming } from "../ShopWords";
import { ListingWords } from "./ListingWords";
import { OfferDelivery } from "./OfferDelivery";
import { PasteText } from "./PasteText";
import { type Photo, PhotoPicker } from "./PhotoPicker";
import { SizesField, wordSaid } from "./SizesField";
import { SoldBy } from "./SoldBy";

type Props = {
  lang: Locale;
  sellerId: string;
  /** The product this one is made after ("another like this one"), or null. */
  like: string | null;
  photosAtMost: number | undefined;
  categories: { id: string; label: string }[];
  /** Where the shop sends (D-180). */
  said: components["schemas"]["ShopDeliveryOut"];
  t: Pick<Messages, "listings" | "banned" | "condition" | "sizes"> & { posts: PasteWords; apiErrors: ListingErrors; digital: ListingDigitalWords; sending: GoesWords; units: UnitWords };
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
// Each form has a number of its own, which goes with the product: MarkX makes one
// product of it, however often it is sent (D-147, as D-128). So "Try again" after a lost
// answer, or after the phone has thrown the page away, never publishes it twice.
//
// What was typed stays on the phone until it is published (D-147,
// `lib/listing-draft.ts`), and with it that number: the form begins with it when the
// page comes back. `like` is the product this one is made after, `start` its words and
// numbers.

const newKey = () => crypto.randomUUID().replaceAll("-", "");
type Made = components["schemas"]["SellerListingDetailOut"];
type Arrived = { id: string; title: string };

export function ListingForm({ start = {}, ...props }: Props & { start?: ListingValues }) {
  const { lang, sellerId, like, t } = props;
  const l = t.listings;
  // What the form begins with; a round of its own, so that it is drawn anew.
  const [from, setFrom] = useState<{ round: number; key: string; sent: boolean; values: ListingValues; again: boolean }>(() => ({ round: 0, key: newKey(), sent: false, values: start, again: false }));
  // Here, and not in the form, which is drawn anew once the text of a post has filled it in (D-210).
  const [photos, setPhotos] = useState<Photo[]>([]);
  /** It was sent, the page went before the answer came, and it is there. */
  const [arrived, setArrived] = useState<Arrived | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const draft = draftOf(sellerId, like);
    if (!draft) return;
    // On a slow phone somebody has typed or chosen something before this page was awake: that stays, and the
    // rest comes back (D-211). So does all of it after "back", where the browser puts a part there by itself.
    const meanwhile = box.current ? typedMeanwhile(box.current) : {};
    let gone = false;
    setFrom((before) => ({ round: before.round + 1, key: draft.key, sent: draft.sent, values: { ...draft.values, ...meanwhile }, again: true }));
    if (draft.sent) {
      void findSent(sellerId, lang, draft.key).then(({ data }) => {
        // Said, and nothing more: what stands in the form is the shop's to keep or to leave.
        if (!gone && data) setArrived({ id: data.product_id, title: data.title });
      });
    }
    return () => {
      gone = true;
    };
  }, [sellerId, like, lang]);
  /** To the product that arrived: its words go; the next one's, written over them by now, stay. */
  const leave = () => dropArrived(sellerId, from, newKey());
  // The browser goes back to where the page stood, further down: these words come first.
  const words = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (from.again) words.current?.scrollIntoView({ block: "center" });
  }, [from.again]);
  return (
    <div ref={box} className="space-y-4">
      <div ref={words} className="empty:hidden">
        {from.again ? (
          <Note tone="ask" role="status" className="space-y-2">
            <p className="font-semibold">{arrived ? <Naming words={l.arrivedLate} at="title" page={lang}>{arrived.title}</Naming> : l.draftBack}</p>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              {arrived ? <PageLink href={`/${lang}/seller/${sellerId}/listings/${arrived.id}?created=before`} onClick={leave} className={BUTTON}>{l.arrivedOpen}</PageLink> : null}
              <button
                type="button"
                onClick={() => {
                  dropDraft(sellerId);
                  setArrived(null);
                  setFrom((before) => ({ round: before.round + 1, key: newKey(), sent: false, values: start, again: false }));
                }}
                className={BUTTON_QUIET}
              >
                {l.draftDrop}
              </button>
            </div>
          </Note>
        ) : null}
      </div>
      <PasteText
        sellerId={sellerId}
        t={t}
        typed={() => draftOf(sellerId, like)?.values ?? from.values}
        onRead={(values) => setFrom((before) => ({ round: before.round + 1, key: before.sent ? newKey() : before.key, sent: false, values, again: false }))}
      />
      <Form key={from.round} {...props} photos={photos} setPhotos={setPhotos} start={from.values} first={from.key} wasSent={from.sent} />
    </div>
  );
}

/** What stands in the form that the page did not put there. */
function typedMeanwhile(part: HTMLElement): ListingValues {
  const form = part.querySelector<HTMLFormElement>("form");
  if (!form) return {};
  const changed = [...form.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>("[name]")].filter((one) =>
    one instanceof HTMLSelectElement ? [...one.options].some((option) => option.value !== "" && option.selected && !option.defaultSelected) : one.type === "hidden" ? false : one.type === "checkbox" || one.type === "radio" ? (one as HTMLInputElement).checked !== (one as HTMLInputElement).defaultChecked : one.value !== one.defaultValue).map((one) => one.name);
  return Object.fromEntries(Object.entries(typedIn(form, {})).filter(([name]) => changed.includes(name)));
}

/** The product that was made from the form with this number, as it is now; null when none
 * arrived; or why that could not be asked. */
async function findSent(sellerId: string, lang: Locale, key: string): Promise<{ data: Made | null; error?: unknown }> {
  const { data, error } = await browserApi.GET("/api/v1/seller/{seller_id}/listings", { params: { path: { seller_id: sellerId }, query: { lang, idempotency_key: key } } });
  if (!data) return { data: null, error };
  if (!data[0]) return { data: null };
  const one = await browserApi.GET("/api/v1/seller/{seller_id}/listings/{product_id}", { params: { path: { seller_id: sellerId, product_id: data[0].product_id }, query: { lang } } });
  return one.data ? { data: one.data } : { data: null, error: one.error };
}

function Form({ lang, sellerId, like, categories, photosAtMost, said: sends, start, first, wasSent, photos, setPhotos, t }: Props & { start: ListingValues; first: string; wasSent: boolean; photos: Photo[]; setPhotos: Dispatch<SetStateAction<Photo[]>> }) {
  const router = useRouter();
  const l = t.listings;
  const d = t.digital;
  const [digital, setDigital] = useState(start.selling === "digital");
  const [kind, setKind] = useState<DigitalKind>(isDigitalKind(start.digital_kind) ? start.digital_kind : "file");
  const [madeToOrder, setMadeToOrder] = useState(start.sold === "made_to_order");
  const [sizes, setSizes] = useState<Sizes>(() => sizesKept(start.choices) ?? NO_SIZES);
  const several = sizes.on && !digital;
  const [reading, setReading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ text: string; code: string } | null>(null);
  /** What was sent before had arrived, and other words stand here now. */
  const [before, setBefore] = useState<Arrived | null>(null);
  const said = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (before) said.current?.scrollIntoView({ block: "nearest" });
  }, [before]);
  const key = useRef(first);
  const sent = useRef(wasSent);
  const typed = useRef<ListingValues>(start);
  const over = useRef(false);
  const session = useRef<string | undefined>(undefined);
  useEffect(() => {
    session.current = sessionMark();
  }, []);
  const seller = encodeURIComponent(sellerId);
  const whole = useRef<HTMLFormElement>(null);
  /** Kept at once with every letter: nobody knows when the phone takes the page away. */
  const keep = (form: HTMLFormElement) => {
    // Not after it is published, and not once somebody has signed out in another tab.
    if (over.current || !session.current || sessionMark() !== session.current) return;
    typed.current = typedIn(form, typed.current);
    keepDraft(sellerId, { like, key: key.current, sent: sent.current, values: typed.current });
  };

  // What is pressed there stands in no field of its own: kept as soon as it is in the form.
  const drawn = useRef(sizes);
  useEffect(() => {
    if (drawn.current === sizes || !whole.current) return;
    drawn.current = sizes;
    keep(whole.current);
  });

  return (
    <form
      ref={whole}
      className="space-y-4"
      onInput={(event) => keep(event.currentTarget)}
      onSubmit={async (event) => {
        event.preventDefault();
        const element = event.currentTarget;
        const form = new FormData(element);
        const body = listingRequest(form, sizes, photos.map((photo) => (photo.colour && sizes.words.colour.includes(photo.colour) ? photo.colour : null)));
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
        setBefore(null);
        upload.set("idempotency_key", key.current);
        let made: Made | null = null;
        if (sent.current) {
          // It may be there already: asked first, for the photos cost the shop's data.
          const { data, error } = await findSent(sellerId, lang, key.current);
          if (error) return void failed(error);
          made = data;
        }
        let arrived = made !== null;
        if (!made) {
          // Written down before it goes: the page may be gone when the answer comes.
          sent.current = true;
          keep(element);
          const answer = await sendForm(`/api/v1/seller/${seller}/listings?lang=${lang}`, upload);
          made = answer.body as Made | null;
          // "Done" without the rest of the answer is an answer that was lost, too.
          if (!answer.ok || !made?.product_id) return void failed(answer.ok ? { error: { code: NETWORK_FAILED } } : answer.body);
          arrived = answer.status === 200;
        }
        if (arrived && !isAsSent(body, made)) {
          // It had arrived, and something else stands here by now: nothing of it is thrown
          // away, and it goes out only when the shop says so once more, as another product.
          key.current = newKey();
          sent.current = false;
          keep(element);
          setBusy(false);
          return setBefore({ id: made.product_id, title: made.title });
        }
        const productId = made.product_id;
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
        <PhotoPicker
          photos={photos}
          onChange={setPhotos}
          onReading={setReading}
          most={photosAtMost}
          colours={several && sizes.kinds.includes("colour") ? { ask: t.sizes.photoColour, any: t.sizes.photoAny, words: sizes.words.colour.map((word) => ({ word, said: wordSaid("colour", word, t.sizes) })) } : undefined}
          t={t}
        />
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
        <label className="block space-y-1"><span className="text-sm font-semibold">{l.price}</span><BirrField name="price" words={t.apiErrors} required defaultValue={start.price} className={FIELD} /></label>
        {digital ? null : <SoldBy unit={start.unit} label={l.soldBy} hint={l.soldByHint} units={t.units} />}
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
            ) : several ? null : (
              <label className="block space-y-1"><span className="text-sm font-semibold">{l.quantity}</span><input name="quantity" type="number" required min={1} step={1} inputMode="numeric" defaultValue={start.quantity} className={FIELD} /></label>
            )}
            <input type="hidden" name="choices" value={JSON.stringify(sizes)} />
            <SizesField value={sizes} onChange={setSizes} madeToOrder={madeToOrder} t={t.sizes} price={t.apiErrors} />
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
          <OfferDelivery said={sends} start={goesKept(start)} lang={lang} href={`/${lang}/seller/${sellerId}/delivery`} t={t} />
          <label className="block space-y-1"><span className="text-sm font-semibold">{l.warrantyMonths}</span><input name="warranty_months" type="number" min={0} max={120} step={1} defaultValue={start.warranty_months ?? 0} inputMode="numeric" className={FIELD} /></label>
        </fieldset>
      )}

      <Note tone="problem" as="section" aria-labelledby="banned-title" className="space-y-2">
        <h2 id="banned-title" className={HEADING}>{l.bannedTitle}</h2>
        <ul className="list-disc space-y-1 pl-5 text-sm">
          {BANNED.map((key) => <li key={key}>{t.banned[key]}</li>)}
        </ul>
        <p className="text-sm"><PageLink href={`/${lang}/banned-items`} className={LINK}>{l.bannedLink}</PageLink></p>
        <label className="flex min-h-12 items-start gap-3 py-2"><input type="checkbox" name="banned" required className="mt-1 h-5 w-5 shrink-0" /><span className="min-w-0 wrap-anywhere">{l.bannedConfirm}</span></label>
      </Note>

      <button type="submit" disabled={busy || reading} className={`${BUTTON} w-full sm:w-auto`}>{busy ? (digital && kind === "file" ? d.uploading : l.publishing) : l.publish}</button>
      {before ? (
        <div ref={said}>
          <Note tone="ask" role="alert" className="space-y-2">
            <p className="font-semibold"><Naming words={l.arrivedOther} at="title" page={lang}>{before.title}</Naming></p>
            <PageLink href={`/${lang}/seller/${sellerId}/listings/${before.id}`} className={LINK}>{l.arrivedOpen}</PageLink>
          </Note>
        </div>
      ) : null}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy || reading} /> : null}
    </form>
  );
}
