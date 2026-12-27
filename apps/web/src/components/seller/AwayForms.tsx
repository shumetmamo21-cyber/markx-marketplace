"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { BUTTON, FIELD } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";

// "We are away" and "We are back" (D-171). The API decides which day may be chosen, and refuses
// while an order still waits for an answer.

type T = Pick<Messages, "hours" | "apiErrors">;

/** One press, and buyers can order again. */
export function BackButton({ sellerId, t }: { sellerId: string; t: T }) {
  const { busy, act } = useActing();
  const [failed, setFailed] = useState("");
  const back = () => act(async () => {
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/back", { params: { path: { seller_id: sellerId } } });
    if (error) setFailed(errorCode(error));
    return !error;
  });
  return (
    <div className="space-y-2">
      <button type="button" disabled={busy} onClick={() => void back()} className={`${BUTTON} w-full sm:w-auto`}>{t.hours.back}</button>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void back()} busy={busy} /> : null}
    </div>
  );
}

/** The day on which the shop is back, and the press that sends it away until then. */
export function AwayForm({ sellerId, first, last, chosen, label, t }: { sellerId: string; first: string; last: string; chosen: string | null; label: string; t: T }) {
  const { busy, act } = useActing();
  const [failed, setFailed] = useState("");
  const [day, setDay] = useState(chosen ?? "");
  const go = () => act(async () => {
    setFailed("");
    const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/away", { params: { path: { seller_id: sellerId } }, body: { back_on: day } });
    if (error) setFailed(errorCode(error));
    return !error;
  });
  return (
    <form
      method="post"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        void go();
      }}
    >
      <label className="block max-w-xs space-y-1">
        <span className="block text-sm font-semibold">{t.hours.awayBack}</span>
        <input type="date" name="back_on" required min={first} max={last} value={day} onChange={(event) => setDay(event.target.value)} className={FIELD} />
      </label>
      <button type="submit" disabled={busy} className={`${BUTTON} w-full sm:w-auto`}>{label}</button>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry="submit" busy={busy} /> : null}
    </form>
  );
}

/** Whether the shop is open on a day of rest for everybody. */
export function RestDayChoice({ sellerId, day, name, isOpen, t }: { sellerId: string; day: string; name: string; isOpen: boolean; t: T }) {
  const { busy, act } = useActing();
  const [failed, setFailed] = useState("");
  const say = () => act(async () => {
    setFailed("");
    const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/rest-days/{day}", { params: { path: { seller_id: sellerId, day } }, body: { is_open: !isOpen } });
    if (error) setFailed(errorCode(error));
    return !error;
  });
  return (
    <div className="space-y-1">
      <button type="button" disabled={busy} onClick={() => void say()} className="min-h-12 font-semibold text-highland underline">{isOpen ? t.hours.restClosed : t.hours.restOpen}<span className="sr-only"> ({name})</span></button>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void say()} busy={busy} /> : null}
    </div>
  );
}
