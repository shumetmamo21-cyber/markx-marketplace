"use client";

import { type SubmitEvent, useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, type ErrorTexts, fill, type Locale } from "@/lib/i18n";
import type { TelegramOffWords } from "@/lib/telegram-off-words";
import { BUTTON_FINAL, BUTTON_QUIET, FIELD, HEADING } from "@/lib/ui";

import { FoldTitle } from "./Fold";
import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";

type Standing = components["schemas"]["TelegramRemovalStateOut"];

// Taking a Telegram account off for good (F-24, D-135): what "Disconnect
// Telegram" does not do. The owner types the password; the API stops signing in
// with that Telegram account at once, or two members of staff agree first where
// no email can call it back. How far it is stands here until it is over.
export function TelegramOff({ initial, lang, t }: { initial: Standing; lang: Locale; t: ErrorTexts & { telegramOff: TelegramOffWords } }) {
  const w = t.telegramOff;
  const { busy, act } = useActing();
  const [standing, setStanding] = useState(initial);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const send = (path: "/api/v1/me/telegram/removal" | "/api/v1/me/telegram/removal/withdraw") => (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const typed = String(new FormData(event.currentTarget).get("password") ?? "");
    void act(async () => {
      setProblem(null);
      const { data, error } = await browserApi.POST(path, { body: { password: typed } });
      if (error || !data) {
        const code = errorCode(error);
        setProblem({ code, text: apiErrorText(t, code) });
        return false;
      }
      setStanding(data);
      return true;
    });
  };
  const password = (
    <label className="block space-y-1">
      <span className="block font-semibold">{w.password}</span>
      <input name="password" type="password" autoComplete="current-password" required maxLength={256} className={FIELD} />
    </label>
  );
  const open = standing.open;
  if (open) {
    const waits = open.status === "waiting";
    return (
      <Note as="section" tone="ask" aria-labelledby="telegram-off" className="space-y-2" data-telegram-off={open.status}>
        <h2 id="telegram-off" className={HEADING}>{waits ? w.waitingTitle : w.forStaffTitle}</h2>
        {waits ? (
          <>
            <p role="status">{fill(w.waiting, { date: formatDateTime(open.cuts_at ?? open.asked_at, lang) })}</p>
            <p className="text-sm">{!open.by_email ? w.waitingStaff : open.waits_for_email ? w.waitingForEmail : w.waitingEmail}</p>
          </>
        ) : (
          <>
            <p role="status">{fill(w.forStaff, { date: formatDateTime(open.asked_at, lang) })}</p>
            <form method="post" className="space-y-3 border-t border-line pt-3 text-sm" onSubmit={send("/api/v1/me/telegram/removal/withdraw")}>
              <p>{w.withdrawLead}</p>
              {password}
              <button type="submit" disabled={busy} className={BUTTON_QUIET}>{w.withdraw}</button>
              {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
            </form>
          </>
        )}
      </Note>
    );
  }
  if (!standing.has_telegram) return null;
  return (
    <details className="rounded-card border border-line bg-white px-4 py-1" data-telegram-off="">
      <FoldTitle>{w.title}</FoldTitle>
      <div className="space-y-3 pb-3 text-sm">
        <p>{w.lead}</p>
        {standing.refusal ? <p className="font-semibold">{standing.refusal === "staff_account" ? w.staffAccount : w.needsEmail}</p> : standing.not_before ? (
          <p className="font-semibold">{fill(w.notBefore, { date: formatDateTime(standing.not_before, lang) })}</p>
        ) : (
          <form
            method="post"
            className="space-y-3"
            onSubmit={send("/api/v1/me/telegram/removal")}
          >
            <ul className="list-disc space-y-1 pl-6">
              <li>{w.happens1}</li>
              <li>{w.happens2}</li>
              {standing.by_email ? <li>{w.happens3}</li> : null}
              <li>{w.happens4}</li>
            </ul>
            {standing.by_email ? null : <p className="font-semibold">{w.byStaff}</p>}
            {password}
            <button type="submit" disabled={busy} className={BUTTON_FINAL}>{w.send}</button>
            {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
          </form>
        )}
      </div>
    </details>
  );
}
