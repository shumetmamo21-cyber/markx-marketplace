"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { detailsOf } from "@/lib/api/details";
import { apiErrorText, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET, FIELD } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { ProblemNotice } from "../Resilience";

type Hours = components["schemas"]["DayHours"];
type Day = { open: boolean; from: string; to: string; pause: boolean; pauseFrom: string; pauseTo: string };

const read = (day: Hours | null, usual: Hours): Day => ({
  open: Boolean(day), from: day?.open ?? usual.open, to: (day?.close ?? usual.close) === "24:00" ? "00:00" : (day?.close ?? usual.close),
  pause: Boolean(day?.break_from), pauseFrom: day?.break_from ?? "12:30", pauseTo: day?.break_to ?? "13:30",
});
// Midnight at the end of a day is 24:00.
const write = (day: Day): Hours | null => day.open
  ? { open: day.from, close: day.to === "00:00" ? "24:00" : day.to, break_from: day.pause ? day.pauseFrom : null, break_to: day.pause ? day.pauseTo : null }
  : null;

/** From when to when a shop is open on each day of the week, with a break if it has one (D-171).
 * The API checks the hours again and names the day that cannot be right. */
export function HoursForm({ sellerId, week, usual, names, waits, t }: { sellerId: string; week: (Hours | null)[]; usual: Hours; names: string[]; /** Orders wait for an answer now. */ waits: boolean; t: Pick<Messages, "hours" | "apiErrors"> }) {
  const h = t.hours;
  const { busy, act } = useActing();
  const [days, setDays] = useState(() => week.map((day) => read(day, usual)));
  const [said, setSaid] = useState<{ code: string; day?: string } | "saved" | null>(null);
  const change = (at: number, now: Partial<Day>) => {
    setSaid(null);
    setDays(days.map((day, index) => (index === at ? { ...day, ...now } : day)));
  };
  const save = () => act(async () => {
    setSaid(null);
    const { error } = await browserApi.PUT("/api/v1/seller/{seller_id}/hours", { params: { path: { seller_id: sellerId } }, body: { week: days.map(write) } });
    const wrong = detailsOf(error).day;
    setSaid(error ? { code: errorCode(error), day: typeof wrong === "number" ? names[wrong] : undefined } : "saved");
    return !error;
  });
  // What the API calls each of them.
  const FIELDS = { from: "open", to: "close", pauseFrom: "break_from", pauseTo: "break_to" };
  const time = (at: number, name: "from" | "to" | "pauseFrom" | "pauseTo", label: string) => (
    <label className="min-w-0 flex-1 basis-32 space-y-1">
      <span className="block text-sm">{label}</span>
      <input type="time" required data-field={`week.${at}.${FIELDS[name]}`} value={days[at]![name]} onChange={(event) => change(at, { [name]: event.target.value })} className={FIELD} />
    </label>
  );
  return (
    <form
      method="post"
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <ul className="divide-y divide-line">
        {days.map((day, at) => (
          <li key={names[at]}>
            <fieldset className="min-w-0 space-y-2 py-3" data-day={at} data-around={`week.${at}`}>
              <legend className="sr-only">{names[at]}</legend>
              <label className="flex min-h-12 flex-wrap items-center gap-x-3">
                <input type="checkbox" checked={day.open} onChange={(event) => change(at, { open: event.target.checked })} className="h-5 w-5 shrink-0" />
                <span aria-hidden="true" className="font-semibold">{names[at]}</span>
                <span className={day.open ? "text-sm text-highland" : "text-sm text-slate"}>{day.open ? h.open : h.closedDay}</span>
              </label>
              {day.open ? (
                <>
                  <div className="flex flex-wrap gap-3">{time(at, "from", h.from)}{time(at, "to", h.to)}</div>
                  <label className="flex min-h-12 items-center gap-3 text-sm">
                    <input type="checkbox" checked={day.pause} onChange={(event) => change(at, { pause: event.target.checked })} className="h-5 w-5 shrink-0" />
                    {h.withBreak}
                  </label>
                  {day.pause ? <div className="flex flex-wrap gap-3">{time(at, "pauseFrom", h.breakFrom)}{time(at, "pauseTo", h.breakTo)}</div> : null}
                </>
              ) : null}
              {at === 0 && day.open ? (
                <button
                  type="button"
                  onClick={() => {
                    setSaid(null);
                    setDays(days.map((one, index) => (index > 0 && index < 5 ? { ...day } : one)));
                  }}
                  className={BUTTON_QUIET}
                >
                  {h.sameForAll}
                </button>
              ) : null}
            </fieldset>
          </li>
        ))}
      </ul>
      <p className="text-sm text-slate">{h.clockHint}</p>
      <button type="submit" disabled={busy} className={`${BUTTON} w-full sm:w-auto`}>{h.save}</button>
      {said === "saved" ? <DoneLine words={waits ? `${h.saved} ${h.savedWaiting}` : h.saved} /> : null}
      {said && said !== "saved" ? <ProblemNotice code={said.code} text={said.day ? `${said.day}: ${apiErrorText(t, said.code)}` : apiErrorText(t, said.code)} retry="submit" busy={busy} /> : null}
    </form>
  );
}
