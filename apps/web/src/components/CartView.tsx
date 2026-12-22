"use client";

import Link from "next/link";
import { type ReactNode, useCallback, useEffect, useState } from "react";

import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { itemsIn, tellCartCount } from "@/lib/cart-count";
import { formatPrice } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { cleanNote, NOTE_MAX_CHARS } from "@/lib/note";

import { DigitalBuyerSteps } from "./DigitalSteps";
import { ProblemNotice } from "./Resilience";
import { ProductThumb } from "./ProductThumb";

type Cart = components["schemas"]["CartOut"];
type Item = components["schemas"]["CartItemOut"];

function problemText(t: Messages["cart"], digital: Messages["digital"], problem: string): string {
  if (problem === "buyer_note_required") return t.problem_note;
  if (problem === "cart_mixes_digital") return digital.cartMixed;
  if (problem === "out_of_stock" || problem === "not_enough_stock") return t.problem_out_of_stock;
  if (problem.endsWith("_not_available")) return t.problem_unavailable;
  return t.problemGeneric;
}

// The cart is read and changed in the browser, because the API keeps a
// visitor's cart by a cookie it sets on these very responses (D-036).
// `empty`: what the page says while nothing is in it, drawn by the server.
export function CartView({ lang, t, conditions, digital, empty, lite = false }: { lang: Locale; t: Messages["cart"]; conditions: Messages["condition"]; digital: Messages["digital"]; empty: ReactNode; lite?: boolean }) {
  const [cart, setCart] = useState<Cart | null>(null);
  // The code of a failed read ("" while none): the cart cannot be shown.
  const [failed, setFailed] = useState("");
  const [busy, setBusy] = useState(false);
  // A change that did not reach the server: the cart stays as it was shown.
  const [problem, setProblem] = useState<{ code: string; retry: () => void } | null>(null);

  const load = useCallback(async () => {
    const { data, error } = await browserApi.GET("/api/v1/cart", { params: { query: { lang } } });
    if (error || !data) setFailed(errorCode(error));
    else {
      setFailed("");
      setCart(data);
    }
  }, [lang]);

  // The number on the header's cart follows every reading and change here.
  useEffect(() => {
    if (cart) tellCartCount(itemsIn(cart));
  }, [cart]);

  useEffect(() => {
    let live = true;
    browserApi.GET("/api/v1/cart", { params: { query: { lang } } }).then(({ data, error }) => {
      if (!live) return;
      if (error || !data) setFailed(errorCode(error));
      else setCart(data);
    });
    return () => {
      live = false;
    };
  }, [lang]);

  const change = async (run: () => Promise<{ data?: Cart; error?: unknown }>) => {
    setBusy(true);
    setProblem(null);
    const { data, error } = await run();
    const code = errorCode(error);
    if (data) setCart(data);
    else if (isConnectionProblem(code)) setProblem({ code, retry: () => void change(run) });
    else await load();
    setBusy(false);
  };

  if (failed) {
    return (
      <div className="space-y-3">
        <ProblemNotice code={failed} text={t.failed} retry={() => void load()} className="text-clay" />
      </div>
    );
  }
  if (!cart) return <p role="status" className="text-slate">{t.loading}</p>;
  if (cart.line_count === 0) return empty;

  const row = (item: Item) => (
    <li key={item.offer_id} className="flex flex-wrap items-start justify-between gap-3 border-t border-line py-4 first:border-t-0">
      <ProductThumb url={item.thumb_url} lite={lite} />
      <div className="min-w-0 flex-1 space-y-1">
        <Link href={`/${lang}/p/${item.product_slug}`} className="font-semibold hover:underline">{item.product_name}</Link>
        <p className="text-sm text-slate">
          {[item.variant_label, item.condition in conditions ? conditions[item.condition as keyof typeof conditions] : item.condition].filter(Boolean).join(" · ")}
        </p>
        {item.price_changed ? (
          <p className="text-sm font-semibold text-clay">{fill(t.priceChanged, { before: formatPrice(item.price_seen_santim, lang), after: formatPrice(item.price_santim, lang) })}</p>
        ) : null}
        {item.digital_delivery ? <p className="text-sm font-semibold text-pine">{digital[`badge_${item.digital_delivery}`]}</p> : null}
        {item.problem ? <p className="text-sm font-semibold text-clay">{problemText(t, digital, item.problem)}</p> : null}
        {item.made_to_order_days != null ? (
          // Made to order (D-114): the buyer's words for the shop, changed here too.
          <form
            className="space-y-2 pt-1"
            onSubmit={(event) => {
              event.preventDefault();
              const words = String(new FormData(event.currentTarget).get("note") ?? "");
              void change(() => browserApi.PUT("/api/v1/cart/items/{offer_id}", {
                params: { path: { offer_id: item.offer_id }, query: { lang } },
                body: { quantity: item.quantity, note: cleanNote(words) },
              }));
            }}
          >
            <p className="text-sm font-semibold text-pine">{fill(t.madeToOrder, { days: item.made_to_order_days })}</p>
            <label className="block space-y-1">
              <span className="block text-sm font-semibold">{t.note}</span>
              <textarea name="note" defaultValue={item.note ?? ""} required maxLength={NOTE_MAX_CHARS} rows={2} className="w-full rounded-card border border-line bg-white p-2" />
            </label>
            <button type="submit" disabled={busy} className="min-h-12 rounded-card border border-highland px-4 text-sm font-semibold">{t.saveNote}</button>
          </form>
        ) : null}
      </div>
      <div className="flex items-center gap-3">
        {item.digital_delivery ? (
          // A digital item is bought one copy at a time (D-115).
          <span className="text-sm">{digital.oneCopy}</span>
        ) : (
        <label className="flex items-center gap-2 text-sm">
          <span className="sr-only">{t.quantity}</span>
          <select
            value={item.quantity}
            disabled={busy}
            onChange={(event) =>
              change(() => browserApi.PUT("/api/v1/cart/items/{offer_id}", {
                params: { path: { offer_id: item.offer_id }, query: { lang } },
                body: { quantity: Number(event.target.value) },
              }))
            }
            className="min-h-12 rounded-card border border-line bg-white px-3"
          >
            {Array.from({ length: Math.max(item.quantity, Math.min(item.available, 20)) }, (_, i) => i + 1).map((n) => (
              <option key={n} value={n}>{n}</option>
            ))}
          </select>
        </label>
        )}
        <span className="price w-28 text-right">{formatPrice(item.line_total_santim, lang)}</span>
        <button
          type="button"
          disabled={busy}
          onClick={() => change(() => browserApi.DELETE("/api/v1/cart/items/{offer_id}", { params: { path: { offer_id: item.offer_id }, query: { lang } } }))}
          className="min-h-12 px-2 text-sm font-semibold underline"
        >
          {t.remove}
        </button>
      </div>
    </li>
  );

  return (
    <div className="space-y-5">
      {cart.has_price_changes ? (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-clay bg-white p-4">
          <p className="font-semibold">{t.changesNotice}</p>
          <button
            type="button"
            disabled={busy}
            onClick={() => change(() => browserApi.POST("/api/v1/cart/accept-changes", { params: { query: { lang } } }))}
            className="min-h-12 rounded-card bg-highland px-4 font-bold text-white"
          >
            {t.acceptChanges}
          </button>
        </div>
      ) : null}
      {problem ? (
        <div className="space-y-2">
          <ProblemNotice code={problem.code} retry={problem.retry} busy={busy} />
        </div>
      ) : null}
      <p className="text-sm text-slate">{cart.is_digital ? digital.cartNote : t.perSeller}</p>
      {cart.groups.map((group) => (
        <section key={group.store_slug} className="rounded-card border border-line bg-white px-4" aria-label={group.store_name}>
          <h2 className="border-b border-line py-3 font-bold">
            <Link href={`/${lang}/s/${group.store_slug}`} className="hover:underline">{fill(t.from, { store: group.store_name })}</Link>
          </h2>
          <ul>{group.items.map(row)}</ul>
        </section>
      ))}
      {cart.is_digital ? <DigitalBuyerSteps t={digital} /> : null}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-card border border-highland bg-white p-4">
        <p className="text-lg">
          {t.itemsTotal}: <span className="price">{formatPrice(cart.items_total_santim, lang)}</span>
        </p>
        {cart.can_check_out ? (
          <Link href={`/${lang}/checkout`} className="inline-flex min-h-12 items-center rounded-card bg-highland text-white px-6 font-bold">{t.checkout}</Link>
        ) : null}
      </div>
    </div>
  );
}
