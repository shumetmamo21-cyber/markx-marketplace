"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { DIGITAL_KEY_MAX_CHARS, DIGITAL_PAYMENTS, keyField, releaseRequest } from "@/lib/digital";
import { apiErrorText, fill } from "@/lib/i18n";
import { paymentLabel } from "@/lib/labels";
import type { Locale } from "@/lib/i18n";
import { arrivalBounds, readyByBounds } from "@/lib/days-ahead";
import type { SellerOrderWords } from "@/lib/order-words";
import { BUTTON, BUTTON_DANGER, BUTTON_FINAL, BUTTON_QUIET, FIELD } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

import { DoneLine } from "./DoneLine";
import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";
import { SameRider } from "./SameRider";

type Order = components["schemas"]["SellerOrderOut"];
type Payment = components["schemas"]["PaymentRecordIn"]["method"];
type Kind = "confirm" | "decline" | "ready" | "dispatch" | "handover" | "failed" | "return" | "payment" | "release" | "unpaid" | "endUnpaid" | "reply";

// Only once the goods are handed over, as the API decides (F-09, D-087): never in advance.
const PAYABLE = ["delivered", "completed", "disputed"];

/** Refusals that say the order stands elsewhere by now: another tab or another
 * member was faster, or the answer to the same action was lost and this is its
 * second try. */
export const MOVED_ON = ["order_not_awaiting_response", "order_move_not_allowed", "order_not_awaiting_handover", "order_not_dispatched", "payment_not_recordable", "already_paid", "order_not_awaiting_payment", "nothing_to_answer", "payment_claim_changed", "payment_problem_with_markx"];

/** What this seller may do next, by the life cycle (G.6); the API checks again.
 * A digital order (D-115) is never packed or carried: once accepted, the
 * shop records the buyer's payment, which releases the item at once. */
export function nextActions(order: Pick<Order, "status" | "delivery_method" | "paid_at" | "problem"> & Partial<Pick<Order, "digital_payment" | "where_to_pay_missing">>): Kind[] {
  if (order.delivery_method === "digital") {
    // Accepted only once the shop has said where buyers pay (D-132).
    const digital: Kind[] = order.status === "placed" ? (order.where_to_pay_missing ? ["decline"] : ["confirm", "decline"]) : order.status === "confirmed" && !order.paid_at ? ["release"] : [];
    if (order.digital_payment?.can_answer) digital.push("unpaid");
    if (order.digital_payment?.can_end) digital.push("endUnpaid");
    if (order.problem && order.problem.status !== "resolved") digital.push("reply");
    return digital;
  }
  const collection = order.delivery_method === "shop_collection";
  const byStatus: Record<string, Kind[]> = {
    placed: ["confirm", "decline"],
    confirmed: ["ready"],
    ready: collection ? ["handover"] : ["dispatch"],
    out_for_delivery: ["handover", "failed"],
    delivery_failed: ["dispatch", "return"],
  };
  const actions = [...(byStatus[order.status] ?? [])];
  if (PAYABLE.includes(order.status) && !order.paid_at) actions.push("payment");
  if (order.problem && order.problem.status !== "resolved") actions.push("reply");
  return actions;
}

/** Goods that leave for another town, or by bus (D-180): with whom, a number to call and the day on
 * which they should arrive. All three are needed: the buyer waits for them. */
function WayToAnotherTown({ byTransport, town, t }: { byTransport: boolean; town: string; t: SellerOrderWords["seller"] }) {
  const { min, max } = arrivalBounds();
  return (
    <>
      <p className="text-sm">{fill(t.farLead, { town })}</p>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{byTransport ? t.farWho : t.farRider}</span><input name="name" autoFocus required maxLength={200} className={FIELD} /></label>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{t.farPhone}</span><input name="phone" type="tel" inputMode="tel" required maxLength={40} className={FIELD} /></label>
      <label className="block space-y-1"><span className="block text-sm font-semibold">{t.farDay}</span><input name="arrives_on" type="date" required min={min} max={max} className={FIELD} /></label>
    </>
  );
}

/** `done`: what an action has led to, said once the page has come again.
 * `movedOn`: said instead where the order was no longer where this page showed
 * it (`MOVED_ON`): the page is read again then too, and shows how it stands.
 * `trades`: whether the shop is active; another one may not accept an order,
 * and is told so instead of being refused (it may still decline it, and go on
 * with those it has). The answer to a problem stands with the problem. */
export function SellerOrderActions({ lang, sellerId, order, done, movedOn, trades, contact = null, t }: { lang: Locale; sellerId: string; order: Order; done: string; movedOn: string; trades: boolean; /** How to reach MarkX, where it is published. */ contact?: string | null; t: SellerOrderWords }) {
  const s = t.seller;
  const d = t.digital;
  const byTransport = order.delivery_method === "transport";
  // To another town, or by bus: then the shop writes with whom, the number and the day (D-180).
  const far = byTransport || (order.shipment.to_other_town ?? false);
  // Nobody took money for what a bus brought: the buyer paid by phone (D-180, D-187).
  const ways: readonly Payment[] = byTransport ? DIGITAL_PAYMENTS : ["cash", ...DIGITAL_PAYMENTS];
  const goesTo = (lang === "am" ? order.delivery_area.town_name_am : order.delivery_area.town_name_en) ?? "";
  // "Mark as packed" comes to stand where "Accept the order" stood.
  const { busy, coming, act } = useActing();
  const [open, setOpen] = useState<Kind | null>(null);
  // The form that was closed again: its button comes back, and the keyboard
  // with it.
  const [closed, setClosed] = useState<Kind | null>(null);
  const [acted, setActed] = useState<"done" | "moved" | null>(null);
  const [problem, setProblem] = useState<{ code: string; text: string; retry: () => void } | null>(null);
  // How often a code may still be tried, as the API said of the last wrong
  // one; before that, and once the page has been read again, as the page says.
  const [tries, setTries] = useState<{ page: Order; left: number } | null>(null);
  const path = { params: { path: { seller_id: sellerId, seller_order_id: order.id } } };

  const run = (call: () => Promise<{ error?: unknown }>) => act(async () => {
    setActed(null);
    setProblem(null);
    const { error } = await call();
    const code = error ? errorCode(error) : "";
    if (!error || MOVED_ON.includes(code)) {
      setOpen(null);
      setActed(error ? "moved" : "done");
      return true;
    }
    const body = (error as { error?: { code?: string; details?: { attempts_left?: number } } }).error;
    // Shown with "try again" only when the connection or the server failed.
    const retry = () => void run(call);
    if (code === "handover_code_wrong") {
      const left = body?.details?.attempts_left ?? 0;
      setTries({ page: order, left });
      setProblem({ code, text: fill(s.codeWrong, { left }), retry });
    } else if (code === "handover_code_locked") setProblem({ code, text: s.codeLocked, retry });
    else if (code === "cash_not_by_transport") setProblem({ code, text: s.noCashByBus, retry });
    else setProblem({ code, text: fill(s.actionFailed, { reason: apiErrorText(t, code) }), retry });
    return false;
  });
  const show = (kind: Kind | null) => {
    setProblem(null);
    setClosed(open);
    setOpen(kind);
  };
  /** The end of every form: its button, and the way back to the choice. */
  const foot = (words: string, look = BUTTON) => (
    <div className="flex flex-wrap gap-2">
      <button type="submit" disabled={busy} className={look}>{words}</button>
      <button type="button" disabled={busy} onClick={() => show(null)} className={BUTTON_QUIET}>{s.formBack}</button>
    </div>
  );

  const actions = nextActions(order).filter((kind) => kind !== "reply" && (trades || kind !== "confirm"));
  if (!actions.length && !acted) return null;
  const label: Record<Kind, string> = {
    confirm: s.confirm, decline: s.decline, ready: s.markReady, dispatch: far ? s.sendFar : s.dispatch, handover: s.handover,
    failed: s.deliveryFailed, return: s.returned, payment: s.recordPayment, release: d.release, unpaid: t.digitalPay.sayNotReceived, endUnpaid: t.digitalPay.endOrder, reply: s.problemReply,
  };
  // Declining and a failed delivery take something away: red (D-113).
  return (
    <Note tone="ask" as="section" className="space-y-3" aria-label={s.toDo}>
      {acted && !coming ? <DoneLine words={acted === "done" ? done : movedOn} className={acted === "done" ? undefined : "font-semibold"} /> : null}
      {order.status === "placed" && !trades ? <p className="font-semibold">{t.apiErrors.seller_not_active}</p> : null}
      <div className="flex flex-wrap gap-2 empty:hidden">
        {/* The button that opened a form is gone while the form stands. */}
        {actions.filter((kind) => kind !== open).map((kind) =>
          // A part made to order is confirmed with its ready day (D-114): a form.
          (kind === "confirm" && !order.needs_ready_by) || kind === "ready" ? (
            <button
              key={kind}
              type="button"
              disabled={busy}
              onClick={() => run(() => browserApi.POST(kind === "confirm" ? "/api/v1/seller/{seller_id}/orders/{seller_order_id}/confirm" : "/api/v1/seller/{seller_id}/orders/{seller_order_id}/ready", path))}
              className={BUTTON}
            >
              {label[kind]}
            </button>
          ) : (
            <button
              key={kind}
              type="button"
              disabled={busy}
              autoFocus={closed === kind && open === null}
              onClick={() => show(kind)}
              className={kind === "confirm" || kind === "release" ? BUTTON : kind === "decline" || kind === "failed" || kind === "unpaid" || kind === "endUnpaid" ? BUTTON_DANGER : BUTTON_QUIET}
            >
              {label[kind]}
            </button>
          ),
        )}
      </div>

      {open === "confirm" ? (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            const readyBy = String(new FormData(event.currentTarget).get("ready_by") ?? "");
            void run(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/confirm", { ...path, body: { ready_by: readyBy } }));
          }}
        >
          <p className="text-sm">{s.readyByLead}</p>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{s.readyBy}</span>
            <input name="ready_by" type="date" required autoFocus min={readyByBounds().min} max={readyByBounds().max} defaultValue={readyByBounds().min} className={FIELD} />
          </label>
          {foot(s.confirm)}
        </form>
      ) : null}

      {open === "decline" || open === "failed" || open === "return" ? (
        <form
          key={open}
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
            const url = {
              decline: "/api/v1/seller/{seller_id}/orders/{seller_order_id}/decline",
              failed: "/api/v1/seller/{seller_id}/orders/{seller_order_id}/delivery-failed",
              return: "/api/v1/seller/{seller_id}/orders/{seller_order_id}/return",
            }[open] as "/api/v1/seller/{seller_id}/orders/{seller_order_id}/decline";
            void run(() => browserApi.POST(url, { ...path, body: { reason } }));
          }}
        >
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{open === "decline" ? s.declineReason : open === "failed" ? s.failedReason : s.returnReason}</span>
            <input name="reason" required autoFocus minLength={3} maxLength={500} className={FIELD} />
          </label>
          {foot(s.send, open === "return" ? BUTTON : BUTTON_FINAL)}
        </form>
      ) : null}

      {open === "dispatch" ? (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const name = String(form.get("name") ?? "").trim();
            const phone = String(form.get("phone") ?? "").trim();
            const who = byTransport ? { courier_name: name || null, courier_phone: phone || null } : { rider_name: name || null, rider_phone: phone || null };
            void run(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/dispatch", { ...path, body: { ...who, ...(far ? { arrives_on: String(form.get("arrives_on") ?? "") || null } : {}) } }));
          }}
        >
          {far ? <WayToAnotherTown byTransport={byTransport} town={goesTo} t={s} /> : null}
          {!far && order.status === "delivery_failed" ? <SameRider before={order.shipment} words={s.riderSame} /> : null}
          {far ? null : <div className="grid gap-2 sm:grid-cols-2">
            <label className="space-y-1"><span className="block text-sm font-semibold">{s.riderName}</span><input name="name" autoFocus maxLength={200} className={FIELD} /></label>
            <label className="space-y-1"><span className="block text-sm font-semibold">{s.riderPhone}</span><input name="phone" type="tel" inputMode="tel" className={FIELD} /></label>
          </div>}
          {foot(far ? s.sendFar : s.dispatch)}
        </form>
      ) : null}

      {open === "handover" ? (
        <form
          method="post"
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            const code = String(new FormData(event.currentTarget).get("code") ?? "").trim();
            void run(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/handover", { ...path, body: { code } }));
          }}
        >
          <p className="text-sm">{byTransport ? s.codeByPhone : s.handoverHint}</p>
          {/* A wrong code says it itself, in red. */}
          {problem?.code === "handover_code_wrong" || problem?.code === "handover_code_locked" ? null : <p className="text-sm text-slate">{fill(s.attemptsLeft, { left: tries?.page === order ? tries.left : order.handover_attempts_left })}</p>}
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{s.codeLabel}</span>
            <input name="code" required autoFocus inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="off" className={`${FIELD} text-center text-2xl tracking-[0.4em]`} />
          </label>
          {foot(s.handover)}
          {/* Somebody who lost the phone: staff call them (D-183). */}
          <p className="border-t border-line pt-2 text-sm wrap-anywhere">{contact ? fill(s.noCode, { contact }) : s.noCodeHelp}</p>
        </form>
      ) : null}

      {open === "payment" ? (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            const form = event.currentTarget;
            // Read each time, also by "Try again": what is chosen now, not what was chosen when it failed.
            void run(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/payment", { ...path, body: { method: String(new FormData(form).get("method")) as Payment } }));
          }}
        >
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{s.paymentMethod}</span>
            <select name="method" autoFocus defaultValue={order.payment_method ?? ways[0]} aria-describedby={byTransport ? "no-cash" : undefined} className={FIELD}>
              {ways.map((m) => <option key={m} value={m}>{paymentLabel(t, m, order.delivery_method)}</option>)}
            </select>
          </label>
          {byTransport ? <p id="no-cash" className="text-sm">{s.noCashByBus}</p> : null}
          {foot(s.recordPayment)}
        </form>
      ) : null}

      {open === "release" ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = event.currentTarget;
            const body = releaseRequest(new FormData(form), order.items);
            if (!body) {
              setProblem({ code: "digital_key_required", text: apiErrorText(t, "digital_key_required"), retry: () => undefined });
              return;
            }
            void run(async () => {
              const now = releaseRequest(new FormData(form), order.items);
              return now ? browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/payment", { ...path, body: now }) : { error: { error: { code: "digital_key_required" } } };
            });
          }}
        >
          <p className="rounded-card border border-clay p-3 text-sm font-semibold">{d.releaseLead}</p>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{s.paymentMethod}</span>
            <select name="method" autoFocus defaultValue={DIGITAL_PAYMENTS.find((m) => m === order.digital_payment?.claims.at(-1)?.method) ?? DIGITAL_PAYMENTS.find((m) => m === order.payment_method) ?? "telebirr"} className={FIELD}>
              {DIGITAL_PAYMENTS.map((m) => <option key={m} value={m}>{t.checkout[`pay_${m}`]}</option>)}
            </select>
          </label>
          {order.items.filter((item) => item.digital_delivery === "key").map((item) => (
            <label key={item.id} className="block space-y-1">
              <span className="text-sm font-semibold">{d.keyFor.split("{title}")[0]}<span lang={langOf(item.title, lang)}>{item.title}</span>{d.keyFor.split("{title}")[1]}</span>
              <input name={keyField(item.id)} required maxLength={DIGITAL_KEY_MAX_CHARS} autoComplete="off" spellCheck={false} className={`${FIELD} font-mono`} />
              <span className="block text-sm text-slate">{d.keyHint}</span>
            </label>
          ))}
          {foot(d.release)}
        </form>
      ) : null}

      {open === "unpaid" ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            // The claim this page shows: one the buyer has made since is not answered unread.
            const claim = order.digital_payment?.claims.at(-1);
            if (claim) void run(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/payment-not-received", { ...path, body: { claim_id: claim.id } }));
          }}
        >
          <p className="text-sm font-semibold">{t.digitalPay.sayNotReceivedLead}</p>
          {foot(t.digitalPay.sayNotReceived, BUTTON_FINAL)}
        </form>
      ) : null}

      {open === "endUnpaid" ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            void run(() => browserApi.POST("/api/v1/seller/{seller_id}/orders/{seller_order_id}/end-unpaid", path));
          }}
        >
          <p className="text-sm font-semibold">{t.digitalPay.endOrderLead}</p>
          {foot(t.digitalPay.endOrder, BUTTON_FINAL)}
        </form>
      ) : null}

      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={problem.retry} busy={busy} /> : null}
    </Note>
  );
}
