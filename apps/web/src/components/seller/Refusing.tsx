"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import { useActing } from "@/lib/acting";
import { priceToSantim } from "@/lib/amounts";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { AREA, BUTTON, BUTTON_DANGER, BUTTON_QUIET, FIELD } from "@/lib/ui";

import { BirrField, type BirrWords } from "../BirrField";
import { DoneLine } from "../DoneLine";
import { ProblemNotice } from "../Resilience";

type Reason = components["schemas"]["ReportReason"];
// Of a person, and not of goods.
const REASONS: Reason[] = ["fraud", "offensive", "spam", "other"];
export type RefusingWords = ErrorTexts & { apiErrors: BirrWords } & Pick<Messages, "refusing"> & { report: Messages["report"]; reasons: Messages["labels"]["reportReason"] };
/** By what the shop knows them. */
export type Whom = { seller_order_id: string } | { question_id: string };

/** "Take no more orders from them" (D-216), below what it means. */
export function RefuseBuyer({ sellerId, whom, t }: { sellerId: string; whom: Whom; t: RefusingWords }) {
  const { busy, act } = useActing();
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState("");
  const refuse = () => act(async () => {
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/buyers-refused", { params: { path: { seller_id: sellerId } }, body: whom });
    if (error) setFailed(errorCode(error));
    else setDone(true);
    return !error;
  });
  if (done) return <DoneLine words={t.refusing.done} />;
  return (
    <>
      <button type="button" disabled={busy} onClick={() => void refuse()} className={BUTTON_DANGER}>{t.refusing.press}</button>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void refuse()} busy={busy} /> : null}
    </>
  );
}

/** One row of the list: who it is, and "Take orders again". */
export function RefusedBuyer({ sellerId, id, t, children }: { sellerId: string; id: string; t: RefusingWords; children: ReactNode }) {
  const { busy, act } = useActing();
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState("");
  const again = () => act(async () => {
    setFailed("");
    const { error } = await browserApi.DELETE("/api/v1/seller/{seller_id}/buyers-refused/{refusal_id}", { params: { path: { seller_id: sellerId, refusal_id: id } } });
    // Taken back already, in another tab.
    if (error && errorCode(error) !== "refusal_not_found") setFailed(errorCode(error));
    else setDone(true);
    return !error;
  });
  return (
    <>
      <div id={`r-${id}`} className="min-w-0 flex-1 basis-48">{children}</div>
      {done ? <DoneLine words={t.refusing.againDone} /> : <button type="button" disabled={busy} aria-describedby={`r-${id}`} onClick={() => void again()} className={BUTTON_QUIET}>{t.refusing.again}</button>}
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void again()} busy={busy} className="basis-full" /> : null}
    </>
  );
}

/** A shop reports a buyer to MarkX: whoever placed this order, or asked this question. */
export function ReportBuyer({ sellerId, whom, t }: { sellerId: string; whom: Whom; t: RefusingWords }) {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState("");
  if (done) return <DoneLine words={t.report.thanks} />;
  return (
    <details>
      <summary className="flex min-h-12 w-fit cursor-pointer items-center font-semibold underline">{t.report.buyer}</summary>
      <form
        className="mt-2 space-y-3"
        onSubmit={async (event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          setBusy(true);
          setFailed("");
          const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/reports", {
            params: { path: { seller_id: sellerId } },
            body: { ...whom, reason: String(form.get("reason")) as Reason, note: String(form.get("note") ?? "").trim() || null },
          });
          setBusy(false);
          if (error) setFailed(errorCode(error));
          else setDone(true);
        }}
      >
        <label className="block space-y-1">
          <span className="font-semibold">{t.report.reason}</span>
          <select name="reason" className={FIELD}>{REASONS.map((reason) => <option key={reason} value={reason}>{t.reasons[reason]}</option>)}</select>
        </label>
        <label className="block space-y-1">
          <span className="font-semibold">{t.report.note}</span>
          <textarea name="note" maxLength={500} rows={2} className={AREA} />
        </label>
        <button type="submit" disabled={busy} className={BUTTON_QUIET}>{t.report.send}</button>
        {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
      </form>
    </details>
  );
}

/** "Only with a confirmed phone number": for no order, for every order, or from a sum on. */
export function ConfirmedNumbers({ sellerId, from, possible, t }: { sellerId: string; /** In santim; 0: every order. */ from: number | null; /** MarkX can confirm numbers now. */ possible: boolean; t: RefusingWords }) {
  const r = t.refusing;
  const router = useRouter();
  const { busy, act } = useActing();
  const [when, setWhen] = useState<"none" | "all" | "sum">(from === null ? "none" : from ? "sum" : "all");
  const [sum, setSum] = useState(from ? String(from / 100) : "");
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState("");
  const pick = (one: typeof when) => {
    setWhen(one);
    setDone(false);
    setFailed("");
  };
  const save = () => act(async () => {
    setDone(false);
    setFailed("");
    const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/buyers-refused/confirmed-numbers", {
      params: { path: { seller_id: sellerId } }, body: { from_santim: when === "none" ? null : when === "all" ? 0 : priceToSantim(sum) },
    });
    if (error) setFailed(errorCode(error));
    else {
      setDone(true);
      router.refresh();
    }
    return !error;
  });
  return (
    <form
      method="post"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <fieldset className="space-y-1">
        <legend className="sr-only">{r.numberTitle}</legend>
        {([["none", r.numberOff], ["all", r.numberAll], ["sum", r.numberFrom]] as const).map(([one, words]) => (
          <label key={one} className="flex min-h-12 items-center gap-3">
            <input type="radio" name="when" value={one} checked={when === one} disabled={!possible && one !== "none" && when !== one} onChange={() => pick(one)} className="h-5 w-5 shrink-0" />{words}
          </label>
        ))}
      </fieldset>
      {when === "sum" ? (
        <label className="block max-w-xs space-y-1">
          <span className="block text-sm font-semibold">{r.numberSum}</span>
          <BirrField words={t.apiErrors} name="sum" data-field="from_santim" required value={sum} onChange={(event) => { setSum(event.target.value); setDone(false); }} className={FIELD} />
        </label>
      ) : null}
      <button type="submit" disabled={busy} className={BUTTON}>{r.numberSave}</button>
      {done ? <DoneLine words={r.numberSaved} /> : null}
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
    </form>
  );
}
