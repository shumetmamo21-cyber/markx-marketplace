"use client";

import { useEffect, useRef, useState } from "react";

import { priceToSantim, santimAsTyped } from "@/lib/amounts";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDay, formatPrice } from "@/lib/format";
import { goesOf } from "@/lib/goes";
import { apiErrorText, fill, listed, type Locale, type Messages } from "@/lib/i18n";
import { LISTING_CONDITIONS } from "@/lib/listing";
import type { ListingErrors } from "@/lib/listing-errors";
import type { GoesWords } from "@/lib/place-words";
import { type Draft, type Drafts, isMissing, wordsOf } from "@/lib/posts";
import { AREA, BUTTON, BUTTON_DANGER, BUTTON_FINAL, BUTTON_QUIET, CARD, CHIP, CHIP_CHOSEN, FIELD, HEADING, LINK } from "@/lib/ui";
import { priced, type UnitWords } from "@/lib/units";

import { BirrField } from "../BirrField";
import { Note } from "../Note";
import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";
import { OfferDelivery } from "./OfferDelivery";
import { wordSaid } from "./SizesField";
import { SoldBy } from "./SoldBy";

type Words = Pick<Messages, "posts" | "condition" | "sizes"> & { apiErrors: ListingErrors; sending: GoesWords; units: UnitWords; soldBy: string };
type Category = { id: string; label: string };
type Props = { lang: Locale; sellerId: string; start: Drafts; categories: Category[]; said: components["schemas"]["ShopDeliveryOut"]; t: Words };
type Refused = { code: string; at: string } | null;

/** How often the page looks while products are being put up, or photos are on their way. */
const LOOK_MS = 4_000;
/** So many drafts the API gives at once (`posts/drafts.py`, PAGE). */
const A_PAGE = 30;

// All drafts that a shop's own posts became (D-210): with photo, title, price and what is missing. What
// holds for all is said once; one press puts up everything that is complete; and each can be changed or
// thrown away first. Nothing goes on sale by itself.
export function PostDrafts({ lang, sellerId, start, categories, said, t }: Props) {
  const p = t.posts;
  const [page, setPage] = useState(start);
  const [only, setOnly] = useState<"need" | null>(null);
  const [busy, setBusy] = useState("");
  const [refused, setRefused] = useState<Refused>(null);
  const [up, setUp] = useState(0);
  const [openTerms, setOpenTerms] = useState(start.for_all.pieces == null && start.for_all.made_to_order_days == null);
  const path = { seller_id: sellerId };

  // As many as stand there already, each time: whoever has pressed "Show more" and is changing one further
  // down keeps it, with all that is typed (each keeps its key).
  const look = async (filter = only, more = false) => {
    const shown = filter === only ? page.drafts.length : 0;
    const drafts = new Map<string, Draft>();
    for (let offset = 0; ; offset += A_PAGE) {
      const { data, error } = await browserApi.GET("/api/v1/seller/{seller_id}/posts", { params: { path, query: { ...(filter ? { only: filter } : {}), offset } } });
      if (!data) return setRefused({ code: errorCode(error), at: "page" });
      for (const one of data.drafts) drafts.set(one.id, one);
      // New ones stand first: they push nothing out.
      const came = Math.max(data.counts.all - page.counts.all, 0);
      if (!data.more || drafts.size >= (shown && shown + came) + (more ? 1 : 0)) return setPage({ ...data, drafts: [...drafts.values()] });
    }
  };

  const waits = page.counts.wanted > 0 || page.drafts.some((one) => one.photos.some((photo) => photo.state === "waiting"));
  const latest = useRef(look);
  useEffect(() => {
    latest.current = look;
  });
  useEffect(() => {
    if (!waits) return;
    const timer = setInterval(() => void (document.visibilityState === "visible" ? latest.current() : undefined), LOOK_MS);
    return () => clearInterval(timer);
  }, [waits]);

  /** One press: what it does, and then the page as it is now. */
  const act = async (at: string, run: () => Promise<{ error?: unknown }>) => {
    setBusy(at);
    setRefused(null);
    const { error } = await run();
    if (error) setRefused({ code: errorCode(error), at });
    else await look();
    setBusy("");
    return !error;
  };
  const putUp = (ids: string[] | null, at: string) => act(at, async () => {
    const before = page.counts.all;
    const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/posts/put-up", { params: { path }, body: { ids } });
    if (data) setUp(before);
    return { error };
  });
  const replace = (one: Draft) => setPage((before) => ({ ...before, drafts: before.drafts.map((each) => (each.id === one.id ? one : each)) }));
  const problem = (at: string) => (refused?.at === at ? <ProblemNotice code={refused.code} text={apiErrorText(t, refused.code)} retry={() => void look()} busy={busy !== ""} /> : null);
  const ready = page.for_all.own && !openTerms;
  const gone = up > page.counts.all ? up - page.counts.all : 0;

  return (
    <div className="space-y-4" data-posts="">
      <p role="status" className="font-semibold">{page.counts.all ? fill(p.counts, { all: page.counts.all, ready: page.counts.ready, need: page.counts.need }) : p.none}</p>
      {gone && !page.counts.wanted ? <Note tone="good" role="status"><p className="font-semibold">{fill(p.wentUp, { n: gone })}</p><PageLink href={`/${lang}/seller/${sellerId}/listings`} className={LINK}>{p.seeThem}</PageLink></Note> : null}
      {(page.held_channels ?? []).map((channel) => <Note key={channel} tone="problem"><p>{fill(p.held, { channel })}</p></Note>)}
      {problem("page")}

      {openTerms ? (
        <form
          className={`${CARD} space-y-3 p-4`}
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const body = { pieces: Number(form.get("pieces")), condition: (String(form.get("condition") ?? "") || null) as Draft["condition"], made_to_order_days: null, own: form.get("own") === "on", ...goesOf(form) };
            void act("terms", () => browserApi.PUT("/api/v1/seller/{seller_id}/posts/for-all", { params: { path }, body })).then((done) => {
              if (done) setOpenTerms(false);
            });
          }}
        >
          <h2 className={HEADING}>{p.forAll}</h2>
          <p className="text-sm text-slate">{p.forAllLead}</p>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{p.pieces}</span>
            <input name="pieces" type="number" required min={1} max={1_000_000} step={1} inputMode="numeric" defaultValue={page.for_all.pieces ?? undefined} className={FIELD} />
            <span className="block text-sm text-slate">{p.piecesHint}</span>
          </label>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{p.condition}</span>
            <select name="condition" required defaultValue={page.for_all.condition ?? ""} className={FIELD}>
              <option value="" disabled>{p.choose}</option>
              {LISTING_CONDITIONS.map((one) => <option key={one} value={one}>{t.condition[one]}</option>)}
            </select>
          </label>
          <OfferDelivery said={said} start={page.for_all.pieces == null ? undefined : { delivers_by_seller_rider: page.for_all.delivers_by_seller_rider ?? true, delivers_by_partner_courier: page.for_all.delivers_by_partner_courier ?? false, offers_shop_collection: page.for_all.offers_shop_collection ?? true, own_town_only: page.for_all.own_town_only ?? false }} lang={lang} href={`/${lang}/seller/${sellerId}/delivery`} t={t} />
          {page.for_all.own ? <input type="hidden" name="own" value="on" /> : (
            <label className="flex min-h-12 items-start gap-3 py-2"><input type="checkbox" name="own" required className="mt-1 h-5 w-5 shrink-0" /><span className="min-w-0 wrap-anywhere">{p.own}</span></label>
          )}
          <button type="submit" disabled={busy !== ""} className={BUTTON}>{p.save}</button>
          {problem("terms")}
        </form>
      ) : (
        <div className={`${CARD} flex flex-wrap items-center justify-between gap-x-4 gap-y-1 p-4`}>
          <p className="min-w-0 wrap-anywhere">{fill(p.saidAll, { pieces: page.for_all.pieces ?? 0, condition: page.for_all.condition ? t.condition[page.for_all.condition] : "" })}</p>
          <button type="button" onClick={() => setOpenTerms(true)} className={BUTTON_QUIET}>{p.changeAll}</button>
        </div>
      )}

      {page.counts.wanted ? <Note role="status"><p className="font-semibold">{fill(p.goingUp, { n: page.counts.wanted })}</p></Note> : null}
      {page.counts.ready ? (
        <div className="space-y-2">
          <button type="button" disabled={!ready || busy !== ""} onClick={() => void putUp(null, "all")} className={`${BUTTON} w-full sm:w-auto`}>{fill(p.putUpAll, { n: page.counts.ready })}</button>
          {ready ? null : <p className="text-sm text-slate">{p.first}</p>}
          {problem("all")}
        </div>
      ) : null}

      {page.counts.all ? (
        <div className="flex flex-wrap gap-2">
          {([null, "need"] as const).map((one) => (
            <button
              key={one ?? "all"}
              type="button"
              aria-pressed={only === one}
              onClick={() => {
                setOnly(one);
                void look(one);
              }}
              className={only === one ? CHIP_CHOSEN : CHIP}
            >
              {one ? p.showNeed : p.showAll}
            </button>
          ))}
        </div>
      ) : null}
      <ul className="space-y-3">
        {page.drafts.map((draft) => (
          <One
            key={draft.id}
            draft={draft}
            lang={lang}
            sellerId={sellerId}
            categories={categories}
            busy={busy !== ""}
            ready={ready}
            t={t}
            onChanged={(one) => {
              replace(one);
              void look();
            }}
            onPutUp={() => void putUp([draft.id], draft.id)}
            onThrow={() => void act(draft.id, () => browserApi.POST("/api/v1/seller/{seller_id}/posts/throw-away", { params: { path }, body: { ids: [draft.id] } })).then((done) => done && setUp((before) => Math.max(before - 1, 0)))}
          >
            {problem(draft.id)}
          </One>
        ))}
      </ul>
      {page.more ? <button type="button" disabled={busy !== ""} onClick={() => void look(only, true)} className={BUTTON_QUIET}>{p.more}</button> : null}
    </div>
  );
}

type OneProps = {
  draft: Draft; lang: Locale; sellerId: string; categories: Category[]; busy: boolean; ready: boolean; t: Words;
  onChanged: (draft: Draft) => void; onPutUp: () => void; onThrow: () => void; children: React.ReactNode;
};

function One({ draft, lang, sellerId, categories, busy, ready, t, onChanged, onPutUp, onThrow, children }: OneProps) {
  const p = t.posts;
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState(false);
  const [refused, setRefused] = useState("");
  const path = { seller_id: sellerId, post_id: draft.id };
  const missing = draft.missing.filter(isMissing);
  const goesUp = draft.state === "wanted";
  const photo = draft.photos.find((one) => one.url);
  // What it goes on sale as: "New · Phones".
  const about = [draft.condition ? t.condition[draft.condition] : "", categories.find((one) => one.id === draft.category_id)?.label.replace(/^[—\s]+/, "")].filter(Boolean).join(" · ");
  const said = (kind: "size" | "colour", words: string[]) => listed(words.map((word) => wordSaid(kind, word, t.sizes)), lang);
  const ofPhoto = async (run: Promise<{ data?: Draft; error?: unknown }>) => {
    const { data, error } = await run;
    setRefused(error ? errorCode(error) : "");
    if (data) onChanged(data);
  };
  return (
    <li className={`${CARD} space-y-3 p-4`} data-draft={draft.id}>
      <div className="flex gap-3">
        <div className="grid h-20 w-20 shrink-0 place-items-center overflow-hidden rounded-card border border-line bg-mist text-center text-xs text-slate">
          {/* eslint-disable-next-line @next/next/no-img-element -- its own signed address, already small */}
          {photo?.url ? <img src={photo.url} alt="" width={80} height={80} className="h-full w-full object-cover" /> : draft.photos.some((one) => one.state === "waiting") ? p.photoWaits : p.noPhoto}
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          <h3 className="font-bold wrap-anywhere">{draft.title || "—"}</h3>
          <p className="font-semibold">{draft.price_santim !== null ? priced(formatPrice(draft.price_santim, lang), draft.unit, t.units) : "—"}</p>
          {about ? <p className="text-sm text-slate">{about}</p> : null}
          {draft.sizes.length ? <p className="text-sm wrap-anywhere">{fill(p.sizesSaid, { words: said("size", draft.sizes) })}</p> : null}
          {draft.colours.length ? <p className="text-sm wrap-anywhere">{fill(p.coloursSaid, { words: said("colour", draft.colours) })}</p> : null}
        </div>
      </div>
      {goesUp ? <p role="status" className="font-semibold text-pine">{p.goesUp}</p> : missing.length ? <p className="font-semibold text-clay">{fill(p.needs, { what: listed(missing.map((one) => p[`m_${one}`]), lang) })}</p> : null}
      {draft.problem ? <p role="alert" className="font-semibold text-clay">{p.failed} {apiErrorText(t, String(draft.problem.code ?? "unknown"))}</p> : null}
      {children}
      {refused ? <ProblemNotice code={refused} text={apiErrorText(t, refused)} /> : null}
      {goesUp ? null : (
        <div className="flex flex-wrap gap-2">
          {missing.length ? null : <button type="button" disabled={busy || !ready} onClick={onPutUp} className={BUTTON}>{p.putUp}<span className="sr-only"> {draft.title}</span></button>}
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className={missing.length && !open ? BUTTON : BUTTON_QUIET}>{open ? p.close : p.change}<span className="sr-only"> {draft.title}</span></button>
          {sure ? null : <button type="button" disabled={busy} onClick={() => setSure(true)} className={BUTTON_DANGER}>{p.throwAway}<span className="sr-only"> {draft.title}</span></button>}
        </div>
      )}
      {sure ? (
        <Note tone="problem" role="alert" className="space-y-2">
          <p className="font-semibold">{p.throwSure}</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy} onClick={onThrow} className={BUTTON_FINAL}>{p.throwYes}</button>
            <button type="button" onClick={() => setSure(false)} className={BUTTON_QUIET}>{p.keep}</button>
          </div>
        </Note>
      ) : null}
      {open && !goesUp ? (
        <>
          {draft.photos.length ? (
            <ul className="flex flex-wrap gap-3">
              {draft.photos.map((one, at) => (
                <li key={one.id} className="w-28 space-y-1 text-sm">
                  {/* eslint-disable-next-line @next/next/no-img-element -- as above */}
                  {one.url ? <img src={one.url} alt={fill(p.photoOf, { n: at + 1, title: draft.title })} width={112} height={112} className="h-28 w-28 rounded-card border border-line object-cover" /> : <p className={one.state === "failed" ? "font-semibold text-clay" : "text-slate"}>{one.state === "failed" ? p.photoFailed : p.photoWaits}</p>}
                  {one.state === "failed" ? <button type="button" onClick={() => void ofPhoto(browserApi.POST("/api/v1/seller/{seller_id}/posts/{post_id}/photos/{photo_id}/again", { params: { path: { ...path, photo_id: one.id } } }))} className={LINK}>{p.photoAgain}</button> : null}
                  {draft.photos.length > 1 || one.state === "failed" ? <button type="button" onClick={() => void ofPhoto(browserApi.DELETE("/api/v1/seller/{seller_id}/posts/{post_id}/photos/{photo_id}", { params: { path: { ...path, photo_id: one.id } } }))} className={LINK}>{p.photoOut}<span className="sr-only"> ({at + 1})</span></button> : null}
                </li>
              ))}
            </ul>
          ) : null}
          <Change
            draft={draft}
            lang={lang}
            categories={categories}
            t={t}
            save={async (body) => {
              const { data, error } = await browserApi.PATCH("/api/v1/seller/{seller_id}/posts/{post_id}", { params: { path }, body });
              if (!data) return errorCode(error);
              setOpen(false);
              onChanged(data);
              return "";
            }}
          />
        </>
      ) : null}
      {draft.left_out.length ? (
        <details>
          <summary className="inline-flex min-h-12 cursor-pointer items-center text-sm font-semibold text-highland underline">{fill(p.leftOut, { n: draft.left_out.length })}<span className="sr-only"> {draft.title}</span></summary>
          <ul className="list-disc pl-5 text-sm wrap-anywhere">{draft.left_out.map((line) => <li key={line}>{line}</li>)}</ul>
          <p className="text-sm text-slate">{p.leftOutWhy}</p>
        </details>
      ) : null}
      <p className="text-sm text-slate">{fill(p.goesOn, { day: formatDay(draft.goes_on, lang) })}</p>
    </li>
  );
}

type Body = components["schemas"]["DraftChangeIn"];

function Change({ draft, lang, categories, t, save }: { draft: Draft; lang: Locale; categories: Category[]; t: Words; save: (body: Body) => Promise<string> }) {
  const p = t.posts;
  const [price, setPrice] = useState(draft.price_santim !== null ? santimAsTyped(draft.price_santim) : "");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState("");
  const likely = new Set(draft.categories);
  const inOrder = [...categories.filter((one) => likely.has(one.id)), ...categories.filter((one) => !likely.has(one.id))];
  return (
    <form
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const text = (name: string) => String(form.get(name) ?? "").trim();
        setBusy(true);
        setRefused(await save({
          title: text("title"), description: text("description") || text("title"), price_santim: priceToSantim(price) ?? 0, unit: text("unit") as Body["unit"], category_id: text("category_id"),
          condition: (text("condition") || null) as Body["condition"], pieces: text("pieces") ? Number(text("pieces")) : null,
          sizes: wordsOf(text("sizes")), colours: wordsOf(text("colours")),
        }));
        setBusy(false);
      }}
    >
      <label className="block space-y-1"><span className="text-sm font-semibold">{p.titleField}</span><input name="title" required maxLength={100} defaultValue={draft.title} className={FIELD} /></label>
      <div className="space-y-1">
        <label className="block space-y-1"><span className="text-sm font-semibold">{p.price}</span><BirrField words={t.apiErrors} required value={price} onChange={(event) => setPrice(event.target.value)} className={FIELD} /></label>
        {draft.price_santim === null && draft.prices.length ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span>{p.inPost}</span>
            {draft.prices.map((one) => <button key={one} type="button" onClick={() => setPrice(santimAsTyped(one))} className={CHIP}>{formatPrice(one, lang)}</button>)}
          </div>
        ) : null}
      </div>
      <SoldBy unit={draft.unit} label={t.soldBy} units={t.units} />
      <label className="block space-y-1">
        <span className="text-sm font-semibold">{p.category}</span>
        <select name="category_id" required defaultValue={draft.category_id ?? ""} className={FIELD}>
          <option value="" disabled>{p.chooseCategory}</option>
          {inOrder.map((one) => <option key={one.id} value={one.id}>{one.label}</option>)}
        </select>
      </label>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block space-y-1">
          <span className="text-sm font-semibold">{p.condition}</span>
          <select name="condition" defaultValue={draft.condition ?? ""} className={FIELD}>
            <option value="">{p.choose}</option>
            {LISTING_CONDITIONS.map((one) => <option key={one} value={one}>{t.condition[one]}</option>)}
          </select>
        </label>
        <label className="block space-y-1"><span className="text-sm font-semibold">{p.pieces}</span><input name="pieces" type="number" min={1} max={1_000_000} step={1} inputMode="numeric" defaultValue={draft.pieces ?? undefined} className={FIELD} /></label>
      </div>
      <label className="block space-y-1"><span className="text-sm font-semibold">{p.sizes}</span><input name="sizes" defaultValue={listed(draft.sizes, lang)} className={FIELD} /></label>
      <label className="block space-y-1"><span className="text-sm font-semibold">{p.colours}</span><input name="colours" defaultValue={listed(draft.colours.map((word) => wordSaid("colour", word, t.sizes)), lang)} className={FIELD} /></label>
      <label className="block space-y-1"><span className="text-sm font-semibold">{p.description}</span><textarea name="description" rows={5} maxLength={5000} defaultValue={draft.description} className={AREA} /></label>
      <details>
        <summary className="inline-flex min-h-12 cursor-pointer items-center text-sm font-semibold text-highland underline">{p.whole}</summary>
        <p className="text-sm whitespace-pre-line wrap-anywhere">{draft.words}</p>
      </details>
      <button type="submit" disabled={busy} className={BUTTON}>{p.save}</button>
      {refused ? <ProblemNotice code={refused} text={apiErrorText(t, refused)} retry="submit" busy={busy} /> : null}
    </form>
  );
}
