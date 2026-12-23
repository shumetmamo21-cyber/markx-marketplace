"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import type { BuyerOrderWords } from "@/lib/order-words";
import type { Messages } from "@/lib/i18n";
import { AREA, BUTTON, BUTTON_DANGER, BUTTON_FINAL, BUTTON_QUIET, FIELD } from "@/lib/ui";

import { AskFirst } from "./AskFirst";
import { DoneLine } from "./DoneLine";
import { PageLink } from "./PageLink";
import { ProblemNotice } from "./Resilience";

type ProblemType = components["schemas"]["ProblemIn"]["problem_type"];
const PROBLEM_TYPES: ProblemType[] = ["not_received", "wrong_item", "not_as_described", "damaged", "suspected_fake", "other"];

type Props = {
  orderId: string;
  part: { id: string; can_cancel: boolean; can_confirm_received: boolean; can_report_problem: boolean };
  /** What an action has led to, said once the page has come again. */
  done: string;
  /** For whoever was signed out meanwhile: why nothing was done, and the way. */
  signIn: { href: string; words: string; why: string };
  /** What is asked before a part is cancelled for good. */
  cancel: { ask: string; yes: string; no: string };
  t: BuyerOrderWords;
  types: Messages["problemType"];
};

// The buyer's buttons on one seller's part. The API decides what is allowed;
// these only appear when it says so (can_*), and it checks again. What it
// refuses is not possible any more: the shop was faster, or the answer to the
// same action was lost and this is its second try. The page is read again then
// and says how the order stands, rather than that nothing worked.
export function OrderActions({ orderId, part, done, signIn, cancel, t, types }: Props) {
  const { busy, coming, act } = useActing();
  // The button that was pressed says so.
  const [doing, setDoing] = useState("");
  const [acted, setActed] = useState<"done" | "moved" | null>(null);
  // The failed action's code and how to send it again.
  const [failed, setFailed] = useState<{ code: string; retry: () => void } | null>(null);
  const [reporting, setReporting] = useState(false);
  // Null until it is asked for the first time.
  const [asking, setAsking] = useState<boolean | null>(null);
  const base = { params: { path: { order_id: orderId, seller_order_id: part.id } } };

  const send = (name: string, run: () => Promise<{ error?: unknown }>) => act(async () => {
    setDoing(name);
    setActed(null);
    setFailed(null);
    const { error } = await run();
    const code = error ? errorCode(error) : "";
    setDoing("");
    setAsking(false);
    if (["not_authenticated", "validation_failed"].includes(code) || (code && isConnectionProblem(code))) {
      setFailed({ code, retry: () => void send(name, run) });
      return false;
    }
    setReporting(false);
    setActed(code ? "moved" : "done");
    return true;
  });
  const cancelPart = () => send("cancel", () => browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/cancel", { ...base, body: {} }));

  const may = part.can_cancel || part.can_confirm_received || part.can_report_problem;
  if (!may && !acted) return null;
  return (
    <div className="space-y-3">
      {acted && !coming ? <DoneLine words={acted === "done" ? done : t.movedOn} className={acted === "done" ? undefined : "font-semibold"} /> : null}
      <div className="flex flex-wrap gap-2 empty:hidden">
        {part.can_confirm_received ? (
          <button type="button" disabled={busy} onClick={() => send("received", () => browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/confirm-received", base))} className={`${BUTTON} w-full sm:w-auto`}>
            {doing === "received" ? t.receiving : t.received}
          </button>
        ) : null}
        {part.can_report_problem && !reporting ? (
          <button type="button" disabled={busy} onClick={() => setReporting(true)} className={BUTTON_DANGER}>
            {t.problem}
          </button>
        ) : null}
        {part.can_cancel && !asking ? <button type="button" autoFocus={asking === false} disabled={busy} onClick={() => setAsking(true)} className={BUTTON_DANGER}>{t.cancel}</button> : null}
      </div>
      {part.can_cancel && asking ? (
        <AskFirst ask={cancel.ask} yes={doing === "cancel" ? t.cancelling : cancel.yes} no={cancel.no} busy={busy} onYes={() => void cancelPart()} onNo={() => setAsking(false)} />
      ) : null}
      {reporting && part.can_report_problem ? (
        <form
          className="space-y-3 rounded-card border border-line p-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            void send("problem", () =>
              browserApi.POST("/api/v1/me/orders/{order_id}/seller-orders/{seller_order_id}/problem", {
                ...base,
                body: { problem_type: String(form.get("type")) as ProblemType, description: String(form.get("description") ?? "").trim() },
              }),
            );
          }}
        >
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{t.problemType}</span>
            {/* The button that opened the form is gone: the reader goes on here. */}
            <select name="type" autoFocus className={FIELD}>
              {PROBLEM_TYPES.map((type) => <option key={type} value={type}>{types[type]}</option>)}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-sm font-semibold">{t.problemDescription}</span>
            <textarea name="description" required minLength={3} maxLength={2000} rows={3} className={AREA} />
          </label>
          <button type="submit" disabled={busy} className={BUTTON_FINAL}>{t.problemSend}</button>
        </form>
      ) : null}
      {failed ? <ProblemNotice code={failed.code} text={failed.code === "not_authenticated" ? signIn.why : t.actionFailed} retry={failed.retry} busy={busy} className="text-clay" /> : null}
      {failed?.code === "not_authenticated" ? <PageLink href={signIn.href} className={BUTTON_QUIET}>{signIn.words}</PageLink> : null}
    </div>
  );
}
