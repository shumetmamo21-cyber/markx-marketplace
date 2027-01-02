"use client";

import { useEffect, useRef, useState } from "react";

import { useActing } from "@/lib/acting";
import { priceToSantim, santimAsTyped } from "@/lib/amounts";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { goesOf } from "@/lib/goes";
import { apiErrorText, fill, listed, type Locale, type Messages } from "@/lib/i18n";
import type { OfferRowWords } from "@/lib/offer-words";
import { BUTTON, BUTTON_QUIET, CARD, LINK } from "@/lib/ui";
import { howMany, priced, unitWord } from "@/lib/units";
import { langOf } from "@/lib/words-lang";

import { BirrField } from "./BirrField";
import { PageLink } from "./PageLink";
import { OfferDelivery } from "./seller/OfferDelivery";
import { SizeCounts } from "./seller/SizeCounts";
import { ProductThumb } from "./ProductThumb";
import { ProblemNotice } from "./Resilience";
import { Mark } from "./StatusBadge";

type Offer = components["schemas"]["SellerOfferOut"];
/** The orders for which pieces are kept in the shop, when the number that was typed is smaller (D-185). */
type Kept = { count: number; orders: { seller_order_id: string; order_code: string; pieces: number }[] };
const keptIn = (error: unknown): Kept | undefined => {
  const details = (error as { error?: { details?: { reserved?: number; orders?: Kept["orders"] } } } | undefined)?.error?.details;
  return details?.orders?.length ? { count: details.reserved ?? 0, orders: details.orders } : undefined;
};

// Quick edit (blueprint I.5): price and stock in place, pause and resume.
// Prices are typed in birr and sent in santim; the API checks the rest. A
// digital item (D-115) keeps no stock: only its price is edited here.
// `hidden`: the shop is not active, and these are the words for it: buyers do
// not see the offer and the API takes no change, so it is only read (D-124).
export function SellerOfferRow({ lang, sellerId, offer, said, hidden, price, t, confirmedText, photosHref }: {
  lang: Locale;
  sellerId: string;
  offer: Offer;
  /** Where the shop sends (D-180). */
  said: components["schemas"]["ShopDeliveryOut"] | undefined;
  hidden: string | null;
  price: string;
  t: OfferRowWords;
  confirmedText: string;
  photosHref: string;
}) {
  const s = t.seller;
  const digital = offer.digital_delivery ?? null;
  // In several sizes (D-209) each has its own number, below; the price here is the one of all.
  const several = offer.choices ?? [];
  const counted = !digital && !several.length;
  const { busy, act } = useActing();
  const [changed, setChanged] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string; code: string; retry?: () => void; kept?: Kept } | null>(null);
  // The fields follow what the server says: a unit that was sold meanwhile, a
  // price somebody else of the shop changed. What was typed and not saved yet
  // stays (D-133): before that the number last typed stood there for good, and
  // saving a price alone put sold stock back.
  const form = useRef<HTMLFormElement>(null);
  const stood = useRef({ price: santimAsTyped(offer.price_santim), stock: String(offer.on_hand) });
  useEffect(() => {
    const now = { price: santimAsTyped(offer.price_santim), stock: String(offer.on_hand) };
    for (const name of ["price", "stock"] as const) {
      const field = form.current?.elements.namedItem(name);
      if (field instanceof HTMLInputElement && priceToSantim(field.value) === priceToSantim(stood.current[name])) field.value = now[name];
    }
    stood.current = now;
  }, [offer.price_santim, offer.on_hand]);
  const path = { params: { path: { seller_id: sellerId, offer_id: offer.id } } };

  /** `saves`: what is typed is stored by this call. "Pause" and "Resume" store
   * nothing: a price that is typed still waits then, and the row says so. */
  const run = (call: () => Promise<{ error?: unknown }>, said: string, saves = false) => act(async () => {
    setNote(null);
    const { error } = await call();
    if (error) {
      const code = errorCode(error);
      const kept = code === "stock_below_reserved" ? keptIn(error) : undefined;
      setNote({ ok: false, text: kept ? fill(s.stockKept, { count: kept.count }) : apiErrorText(t, code), code, kept, // What stands in the fields now, not what stood there when it did not arrive.
        retry: () => (saves ? form.current?.requestSubmit() : void run(call, said, saves)) });
      return false;
    }
    setNote({ ok: true, text: said, code: "" });
    if (saves) setChanged(false);
    return true;
  });
  const typed = (form: HTMLFormElement) => {
    const answers = new FormData(form);
    // What cannot be read is not saved (the field says so): it is no other price either.
    return { price: priceToSantim(String(answers.get("price") ?? "")) ?? 0, stock: counted ? Number(answers.get("stock")) : offer.on_hand };
  };

  const statusText = s[`offer_${offer.status}` as "offer_active"] ?? offer.status;
  const photos = <PageLink href={photosHref} className={BUTTON_QUIET}>{s.photosLink}</PageLink>;
  return (
    <li className={`${CARD} space-y-3 p-4`}>
      <div className="flex flex-wrap items-start gap-3">
        <ProductThumb url={offer.thumb_url} size={48} />
        <div className="min-w-0 flex-1 basis-40">
          <p lang={langOf(offer.product_name, lang)} className="font-semibold wrap-anywhere">{offer.product_name}</p>
          <p className="text-sm text-slate">
            {[offer.variant_label, t.condition[offer.condition as keyof Messages["condition"]] ?? offer.condition].filter(Boolean).join(" · ")}
          </p>
          {digital ? <p className="text-sm font-semibold text-pine">{t.digital[`badge_${digital}`]}</p> : null}
          <p className="text-sm text-slate">{confirmedText}</p>
        </div>
        <div className="flex flex-wrap gap-1">
          {hidden ? <Mark tone="ended">{hidden}</Mark> : (
            <>
              <Mark tone={offer.status === "active" ? "waiting" : "problem"}>{statusText}</Mark>
              {offer.is_low_stock ? <Mark tone="problem">{offer.available > 0 ? s.lowStock : s.soldOut}</Mark> : null}
              {offer.needs_confirmation ? <Mark tone="problem">{s.needsConfirmation}</Mark> : null}
            </>
          )}
        </div>
      </div>
      {hidden ? (
        <p className="flex flex-wrap gap-x-4 text-sm">
          <span className="price font-bold">{price}</span>
        </p>
      ) : (
        <form
          ref={form}
          className="flex flex-wrap items-end gap-2"
          onChange={(event) => {
            const { price, stock } = typed(event.currentTarget);
            setChanged(price !== offer.price_santim || stock !== offer.on_hand);
          }}
          onSubmit={(event) => {
            event.preventDefault();
            const { price, stock } = typed(event.currentTarget);
            void run(async () => {
              if (price !== offer.price_santim) {
                const { error } = await browserApi.PATCH("/api/v1/seller/{seller_id}/offers/{offer_id}", { ...path, body: { price_santim: price } });
                if (error) return { error };
                stood.current.price = santimAsTyped(price);
              }
              if (stock !== offer.on_hand) {
                const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/offers/{offer_id}/stock", { ...path, body: { on_hand: stock } });
                if (error) return { error };
                // What is saved is no longer only typed: one that is sold before
                // the page answers is taken off the number that stands there.
                stood.current.stock = String(stock);
              }
              return {};
            }, s.saved, true);
          }}
        >
          <label className="space-y-1">
            <span className="block text-sm font-semibold">{priced(s.price, offer.unit, t.units)}</span>
            <BirrField name="price" words={t.apiErrors} required defaultValue={santimAsTyped(offer.price_santim)} className="min-h-12 w-36 rounded-card border border-line bg-white px-3" />
          </label>
          {counted ? (
            <label className="space-y-1">
              <span className="block text-sm font-semibold">{s.stockInShop}{offer.unit === "piece" ? "" : ` (${unitWord(2, offer.unit, t.units)})`}</span>
              <input name="stock" type="number" required min={0} inputMode="numeric" defaultValue={offer.on_hand} className="min-h-12 w-24 rounded-card border border-line bg-white px-3" />
            </label>
          ) : null}
          {/* One of many on the page: loud only where something waits to be saved. */}
          <button type="submit" disabled={busy} className={changed ? BUTTON : BUTTON_QUIET}>{s.save}</button>
          {offer.status === "active" || offer.status === "paused" ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => (offer.status === "active"
                ? run(() => browserApi.POST("/api/v1/seller/{seller_id}/offers/{offer_id}/pause", path), s.offerNowPaused)
                : run(() => browserApi.POST("/api/v1/seller/{seller_id}/offers/{offer_id}/resume", path), s.offerNowLive))}
              className={BUTTON_QUIET}
            >
              {offer.status === "active" ? s.pause : s.resume}
            </button>
          ) : null}
          {photos}
        </form>
      )}
      {offer.made_to_order_days || digital ? null : (
        <div className="space-y-1 text-sm" data-stock="">
          <p>{fill(s.stockNumbers, { shop: howMany(offer.on_hand, offer.unit, t.units), kept: offer.reserved, free: offer.available })}</p>
          {offer.on_the_way ? <p className="text-slate">{fill(s.stockAway, { count: offer.on_the_way })}</p> : null}
        </div>
      )}
      {several.length && !hidden && !offer.made_to_order_days ? (
        <details>
          <summary className="min-h-12 cursor-pointer py-3 text-sm font-semibold text-highland underline">{fill(t.sizes.several, { count: several.length })}: {listed(several.map((one) => `${one.words.join(" ")} (${one.on_hand})`), lang)}</summary>
          <SizeCounts lang={lang} sellerId={sellerId} productId={offer.product_id} choices={several} t={t} />
        </details>
      ) : null}
      {/* How many one order may take (D-215). */}
      {!hidden && !digital ? (
        <details data-most="">
          <summary className="min-h-12 cursor-pointer py-3 text-sm font-semibold text-highland underline">{offer.most_per_order === null ? s.most : fill(s.mostNow, { count: howMany(offer.most_per_order, offer.unit, t.units) })}</summary>
          <form
            className="flex flex-wrap items-end gap-2 text-sm"
            onSubmit={(event) => {
              event.preventDefault();
              const most = String(new FormData(event.currentTarget).get("most_per_order") ?? "").trim();
              void run(() => browserApi.PATCH("/api/v1/seller/{seller_id}/offers/{offer_id}", { ...path, body: { most_per_order: most ? Number(most) : null } }), s.saved);
            }}
          >
            <label className="space-y-1">
              <span className="block">{s.mostHint}</span>
              <input name="most_per_order" type="number" min={1} max={999} step={1} inputMode="numeric" aria-label={s.most} defaultValue={offer.most_per_order ?? undefined} className="min-h-12 w-24 rounded-card border border-line bg-white px-3" />
            </label>
            <button type="submit" disabled={busy} className={BUTTON_QUIET}>{s.save}</button>
          </form>
        </details>
      ) : null}
      {/* One product can be kept in the shop's town, or at the shop (D-180). While the shop sends nowhere
          there is nothing to choose. */}
      {!hidden && !digital && said && (said.own_town !== "none" || said.other_towns !== "none") ? (
        <details>
          <summary className="min-h-12 cursor-pointer py-3 text-sm font-semibold text-highland underline">{t.sending.change}</summary>
          <form
            className="space-y-1 text-sm"
            onSubmit={(event) => {
              event.preventDefault();
              const goes = goesOf(new FormData(event.currentTarget));
              void run(() => browserApi.PATCH("/api/v1/seller/{seller_id}/offers/{offer_id}", { ...path, body: goes }), t.sending.changed);
            }}
          >
            <OfferDelivery key={JSON.stringify([offer.delivers_by_seller_rider, offer.delivers_by_partner_courier, offer.offers_shop_collection, offer.own_town_only])} said={said} start={offer} lang={lang} href={`/${lang}/seller/${sellerId}/delivery`} t={t} />
            <button type="submit" disabled={busy} className={BUTTON_QUIET}>{s.save}</button>
          </form>
        </details>
      ) : null}
      {hidden ? <p>{photos}</p> : null}
      {note?.ok ? <p role="status" className="text-sm font-semibold text-highland">{note.text}</p> : null}
      {note?.ok && changed ? <p role="status" className="text-sm font-semibold text-clay">{s.typedNotSaved}</p> : null}
      {note && !note.ok ? <ProblemNotice code={note.code} text={note.text} retry={note.retry} busy={busy} className="text-sm font-semibold text-clay" /> : null}
      {note?.kept ? (
        <ul className="flex flex-wrap gap-x-4" data-kept-orders="">
          {note.kept.orders.map((one) => <li key={one.seller_order_id}><PageLink href={`/${lang}/seller/${sellerId}/orders/${one.seller_order_id}`} className={LINK}>{fill(s.stockKeptOrder, { code: one.order_code, count: howMany(one.pieces, offer.unit, t.units) })}</PageLink></li>)}
          {/* The API names twenty of them at most. */}
          {note.kept.orders.reduce((sum, one) => sum + one.pieces, 0) < note.kept.count ? <li><PageLink href={`/${lang}/seller/${sellerId}/orders`} className={LINK}>{s.navOrders} …</PageLink></li> : null}
        </ul>
      ) : null}
    </li>
  );
}
