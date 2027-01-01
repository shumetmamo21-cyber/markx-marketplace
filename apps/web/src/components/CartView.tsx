"use client";

import { useRouter } from "next/navigation";
import { type MouseEvent, type ReactNode, useCallback, useEffect, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { productAddress } from "@/lib/browse";
import { itemsIn, tellCartCount } from "@/lib/cart-count";
import { itemNeeds } from "@/lib/cart-words";
import { formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { howLong } from "@/lib/how-long";
import { SHOP, TRUCK } from "@/lib/icons";
import { type MyPlace, placeName } from "@/lib/my-place";
import { cleanNote, NOTE_MAX_CHARS } from "@/lib/note";
import { AREA, BUTTON, BUTTON_QUIET, CARD, HEADING } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

import { DigitalBuyerSteps } from "./DigitalSteps";
import { DoneLine } from "./DoneLine";
import { Icon } from "./Icon";
import { Note } from "./Note";
import { OpeningLine } from "./OpeningLine";
import { PageLink } from "./PageLink";
import { ProductThumb } from "./ProductThumb";
import { ProblemNotice } from "./Resilience";
import { isStopped, StopsDelivery } from "./StopsDelivery";

type Cart = components["schemas"]["CartOut"];
type Item = components["schemas"]["CartItemOut"];
type Answer = Promise<{ data?: Cart; error?: unknown }>;

/** What is typed for a shop that makes the item, as it is saved (D-114). */
const noteIn = (form: HTMLFormElement) => cleanNote(String(new FormData(form).get("note") ?? ""));

/** What it costs to have one shop's goods brought to the buyer's place, and how long it takes; or that
 * the shop does not send them there (D-180). */
function GroupDelivery({ group, place, lang, t, time }: { group: Cart["groups"][number]; place: string; lang: Locale; t: Messages["cart"]; time: Messages["time"] }) {
  const options = group.delivery_options ?? [];
  const [way] = options.filter((option) => option.method !== "shop_collection").sort((a, b) => a.fee_santim - b.fee_santim);
  const town = lang === "am" ? group.town_name_am : group.town_name_en;
  if (isStopped(group.items)) {
    return (
      <p className="flex items-start gap-2 pt-3 text-sm font-semibold text-clay" data-cart-delivery="">
        <Icon d={TRUCK} className="h-5 w-5 shrink-0 text-highland" />
        <StopsDelivery items={group.items} place={place} collectIn={options.length ? town : null} lang={lang} t={t} />
      </p>
    );
  }
  const words = way
    ? fill(way.fee_santim === 0 ? t.comesFree : t.comes, { place, price: formatPrice(way.fee_santim, lang), time: howLong(way.promised_hours ?? 24, { time }) })
    : fill(options.length ? t.fetchOnly : t.notThere, { place, town });
  return <p className={`flex items-start gap-2 pt-3 text-sm ${way ? "" : "font-semibold text-clay"}`} data-cart-delivery=""><Icon d={TRUCK} className="h-5 w-5 shrink-0 text-highland" />{words}</p>;
}

// The cart is read and changed in the browser, because the API keeps a
// visitor's cart by a cookie it sets on these very responses (D-036). Each
// shop's items stand on a card of their own; what they come to and the way on
// stay at the bottom of a phone's screen (`.buy-bar`), and beside the cards on
// a wide one (D-124). `empty`: what the page says while nothing is in it. `place`:
// where the goods should go, once the buyer has said it (D-180).
export function CartView({ lang, t, conditions, digital, opening, time, place = null, newBuyers, empty }: { lang: Locale; t: Messages["cart"]; conditions: Messages["condition"]; digital: Messages["digital"]; opening: Messages["opening"]; time: Messages["time"]; place?: MyPlace | null; /** The most that somebody new may order for, and the words about it (D-212). */ newBuyers?: { most: number; words: string }; empty: ReactNode }) {
  const [cart, setCart] = useState<Cart | null>(null);
  // The code of a failed read ("" while none): the cart cannot be shown.
  const [failed, setFailed] = useState("");
  const router = useRouter();
  // After "Remove" the next item stands where the finger is.
  const { busy, act } = useActing({ reads: false });
  // A change that did not reach the server: the cart stays as it was shown.
  const [problem, setProblem] = useState<{ code: string; retry: () => void } | null>(null);
  // The new prices were accepted: said in their place, until the next change.
  const [accepted, setAccepted] = useState(false);

  const zone = place?.zone;
  const read = useCallback(async () => {
    const answer = await browserApi.GET("/api/v1/cart", { params: { query: { lang, zone } } });
    // A town that is not on the list any more is as if none were chosen.
    return zone && errorCode(answer.error) === "zone_not_found" ? browserApi.GET("/api/v1/cart", { params: { query: { lang } } }) : answer;
  }, [lang, zone]);
  const load = useCallback(async () => {
    const { data, error } = await read();
    if (error || !data) setFailed(errorCode(error));
    else {
      setFailed("");
      setCart(data);
    }
  }, [read]);

  // The number on the header's cart follows every reading and change here.
  useEffect(() => {
    if (cart) tellCartCount(itemsIn(cart));
  }, [cart]);

  useEffect(() => {
    let live = true;
    void read().then(({ data, error }) => {
      if (!live) return;
      if (error || !data) setFailed(errorCode(error));
      else setCart(data);
    });
    return () => {
      live = false;
    };
  }, [read]);

  const change = (run: () => Answer, { accepts = false, then }: { accepts?: boolean; then?: (cart: Cart) => void } = {}) => act(async () => {
    setProblem(null);
    setAccepted(false);
    const { data, error } = await run();
    const code = errorCode(error);
    if (data) {
      setCart(data);
      setAccepted(accepts);
      then?.(data);
    } else if (isConnectionProblem(code)) setProblem({ code, retry: () => void change(run, { accepts, then }) });
    else await load();
    return Boolean(data);
  });
  const put = (item: Item, body: { quantity: number; note?: string | null }): Answer =>
    browserApi.PUT("/api/v1/cart/items/{offer_id}", { params: { path: { offer_id: item.offer_id }, query: { lang, zone } }, body });

  // Words typed for a shop and not saved are never passed over on the way to
  // checkout: they are saved first, or the browser says what is missing.
  const checkOut = (event: MouseEvent) => {
    const items = new Map(cart?.groups.flatMap((group) => group.items).map((item) => [item.offer_id, item]));
    const typed = [...document.querySelectorAll<HTMLFormElement>("form[data-note]")].flatMap((form) => {
      const item = items.get(form.dataset.note ?? "");
      return item && noteIn(form) !== cleanNote(item.note ?? "") ? [{ form, item }] : [];
    });
    if (!typed.length) return;
    event.preventDefault();
    if (!typed.every(({ form }) => form.reportValidity())) return;
    const notes = typed.map(({ form, item }) => ({ item, note: noteIn(form) }));
    const save = async () => {
      let answer: Awaited<Answer> = {};
      for (const { item, note } of notes) {
        answer = await put(item, { quantity: item.quantity, note });
        if (!answer.data) break;
      }
      return answer;
    };
    void change(save, { then: (saved) => saved.can_check_out && router.push(`/${lang}/checkout`) });
  };

  if (failed) {
    return (
      <div className="space-y-3">
        <ProblemNotice code={failed} text={t.failed} retry={() => void load()} always className="text-clay" />
      </div>
    );
  }
  if (!cart) {
    return (
      <div className="space-y-4">
        <p role="status" className="sr-only">{t.loading}</p>
        {[0, 1].map((card) => (
          <div key={card} aria-hidden="true" className={`${CARD} space-y-4 p-4`}>
            <div className="skeleton h-5 w-1/2" />
            <div className="flex gap-3">
              <div className="skeleton h-20 w-20 shrink-0" />
              <div className="flex-1 space-y-3">
                <div className="skeleton h-5" />
                <div className="skeleton h-5 w-2/3" />
              </div>
            </div>
          </div>
        ))}
      </div>
    );
  }
  if (cart.line_count === 0) return empty;

  const row = (item: Item) => (
    <li key={item.offer_id} className="flex flex-wrap gap-3 border-t border-line py-4 first:border-t-0">
      <ProductThumb url={item.thumb_url} size={80} />
      <div className="min-w-0 flex-1 basis-36 space-y-1">
        <PageLink id={`item-${item.offer_id}`} lang={langOf(item.product_name, lang)} href={productAddress(lang, item.product_slug, item.variant_id)} className="inline-flex min-h-12 items-center font-semibold wrap-anywhere hover:underline">{item.product_name}</PageLink>
        <p className="text-sm text-slate">
          {[item.variant_label, item.condition in conditions ? conditions[item.condition as keyof typeof conditions] : item.condition].filter(Boolean).join(" · ")}
        </p>
        {itemNeeds({ cart: t, digital }, item, lang).map((words) => <p key={words} className="text-sm font-semibold text-clay">{words}</p>)}
        {item.digital_delivery ? <p className="text-sm font-semibold text-pine">{digital[`badge_${item.digital_delivery}`]}</p> : null}
        {item.made_to_order_days != null ? (
          // Made to order (D-114): the buyer's words for the shop, changed here too.
          <form
            className="space-y-2 pt-1"
            data-note={item.offer_id}
            onSubmit={(event) => {
              event.preventDefault();
              const note = noteIn(event.currentTarget);
              void change(() => put(item, { quantity: item.quantity, note }));
            }}
          >
            <p className="text-sm font-semibold text-pine">{fill(t.madeToOrder, { days: item.made_to_order_days })}</p>
            <label className="block space-y-1">
              <span className="block text-sm font-semibold">{t.note}</span>
              <textarea name="note" aria-describedby={`item-${item.offer_id}`} defaultValue={item.note ?? ""} required maxLength={NOTE_MAX_CHARS} rows={2} className={AREA} />
            </label>
            <button type="submit" disabled={busy} className={BUTTON_QUIET}>{t.saveNote}</button>
          </form>
        ) : null}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1">
          {item.digital_delivery ? (
            // A digital item is bought one copy at a time (D-115).
            <span className="text-sm">{digital.oneCopy}</span>
          ) : (
            <label className="flex items-center gap-2 text-sm">
              <span className="sr-only">{t.quantity}</span>
              <select
                aria-describedby={`item-${item.offer_id}`}
                value={item.quantity}
                disabled={busy}
                onChange={(event) => {
                  // Read now: by the time of a "try again" it shows the old one.
                  const quantity = Number(event.target.value);
                  void change(() => put(item, { quantity }));
                }}
                className="min-h-12 rounded-card border border-line bg-white px-3"
              >
                {Array.from({ length: Math.max(item.quantity, Math.min(item.available, 20)) }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>{n}</option>
                ))}
              </select>
            </label>
          )}
          <button
            type="button"
            aria-describedby={`item-${item.offer_id}`}
            disabled={busy}
            onClick={() => change(() => browserApi.DELETE("/api/v1/cart/items/{offer_id}", { params: { path: { offer_id: item.offer_id }, query: { lang, zone } } }))}
            className="min-h-12 px-2 text-sm font-semibold underline"
          >
            {t.remove}
          </button>
          <p className="ml-auto text-right">
            <span className="price block text-lg">{formatPrice(item.line_total_santim, lang)}</span>
            {item.quantity > 1 ? <span className="price block text-sm text-slate">{fill(t.each, { price: formatPrice(item.price_santim, lang) })}</span> : null}
          </p>
        </div>
      </div>
    </li>
  );

  // What stands beside the total is the goods only: the delivery is on each shop's card once the place
  // is known, and comes on top.
  const brought = cart.groups.some((group) => group.delivery_options?.some(({ fee_santim }) => fee_santim > 0));
  const onTop = cart.is_digital ? null : !place ? t.deliveryLater : brought ? t.deliveryOnTop : null;

  return (
    <div className="space-y-4">
      {cart.has_price_changes || accepted ? (
        <Note tone={accepted ? "good" : "problem"} role={accepted ? undefined : "alert"} className="flex flex-wrap items-center justify-between gap-3">
          {accepted ? <DoneLine words={t.accepted} /> : <p className="font-semibold">{t.changesNotice}</p>}
          {/* Accepted, it stays a moment: a second tap must not land on what
              would come up in its place. */}
          {accepted && !busy ? null : (
            <button
              type="button"
              disabled={busy}
              onClick={() => change(() => browserApi.POST("/api/v1/cart/accept-changes", { params: { query: { lang, zone } } }), { accepts: true })}
              className={BUTTON}
            >
              {t.acceptChanges}
            </button>
          )}
        </Note>
      ) : null}
      {problem ? (
        <div className="space-y-2">
          <ProblemNotice code={problem.code} retry={problem.retry} busy={busy} />
        </div>
      ) : null}
      <p className="text-sm text-slate">{cart.is_digital ? digital.cartNote : t.perSeller}</p>
      <div className="space-y-4 lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,20rem)] lg:items-start lg:gap-4 lg:space-y-0">
        <div className="space-y-4">
          {cart.groups.map((group) => (
            <section key={group.store_slug} className={`${CARD} px-4`} aria-label={group.store_name}>
              <h2 className={`${HEADING} border-b border-line`}>
                <PageLink href={`/${lang}/s/${group.store_slug}`} className="flex min-h-12 items-center gap-2 wrap-anywhere hover:underline">
                  <Icon d={SHOP} className="h-5 w-5 text-highland" />
                  {fill(t.from, { store: group.store_name })}
                </PageLink>
              </h2>
              <OpeningLine opening={group.opening} lang={lang} t={opening} className="pt-3" />
              {place && !cart.is_digital && group.delivery_options ? <GroupDelivery group={group} place={placeName(place, lang)} lang={lang} t={t} time={time} /> : null}
              <ul>{group.items.map(row)}</ul>
            </section>
          ))}
          {cart.is_digital ? <DigitalBuyerSteps t={digital} /> : onTop ? <p className="text-sm text-slate lg:hidden">{onTop}</p> : null}
        </div>
        <div className="buy-bar flex flex-wrap items-center justify-between gap-x-3 gap-y-2 lg:sticky lg:top-24 lg:block lg:space-y-3 lg:rounded-card lg:border lg:border-line lg:bg-white lg:p-4 lg:shadow-card">
          <h2 className={`${HEADING} max-lg:sr-only`}>{t.summary}</h2>
          <p className="lg:flex lg:items-baseline lg:justify-between lg:gap-3">
            <span className="block text-sm">{t.itemsTotal} ({itemsIn(cart)})</span>
            <span className="price block whitespace-nowrap text-lg">{formatPrice(cart.items_total_santim, lang)}</span>
          </p>
          {onTop ? <p className="text-sm text-slate max-lg:hidden">{onTop}</p> : null}
          {newBuyers && cart.items_total_santim >= newBuyers.most ? <p className="basis-full text-sm" data-above-new-buyers="">{newBuyers.words}</p> : null}
          {cart.can_check_out ? (
            <PageLink href={`/${lang}/checkout`} onClick={checkOut} className={`${BUTTON} text-center max-lg:px-4 lg:w-full`}>{t.checkout}</PageLink>
          ) : (
            <p className="text-sm font-semibold text-clay">{t.answerFirst}</p>
          )}
        </div>
      </div>
    </div>
  );
}
