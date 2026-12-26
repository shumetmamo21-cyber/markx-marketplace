"use client";

import { useEffect, useState } from "react";

import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { ProblemNotice } from "./Resilience";

const WORDS = "text-lg font-semibold";

/** Where "No more emails" and "This is not mine" in an email about an order without an account lead
 * (D-167). Opening the page does nothing: mail programs open links on their own (D-122). One press
 * here does it. What stands after the "#" never reaches a server with the page; it is taken out of
 * the address at once. "No more" can be taken back here. */
export function OrderEmails({ t }: { t: ErrorTexts & Pick<Messages, "orderEmails"> }) {
  const w = t.orderEmails;
  const [token, setToken] = useState<string | null>(null);
  const [answer, setAnswer] = useState<{ emails: boolean; can_undo: boolean } | null>(null);
  const [problem, setProblem] = useState<{ code: string; again: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const read = () => {
      const found = /^#([sn]\.[0-9a-f]{32}\.[0-9a-f]{64})/.exec(window.location.hash)?.[1];
      if (!found) return false;
      window.history.replaceState(null, "", window.location.pathname);
      setToken(found);
      setAnswer(null);
      setProblem(null);
      return true;
    };
    // Without a link in the address the page says what it is for.
    const first = setTimeout(() => {
      if (!read()) setToken((now) => now ?? "");
    }, 0);
    window.addEventListener("hashchange", read);
    return () => {
      clearTimeout(first);
      window.removeEventListener("hashchange", read);
    };
  }, []);

  if (token === null) return null;
  if (!token) return <p>{w.none}</p>;
  const press = async (again: boolean) => {
    setBusy(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/guest-orders/emails", { body: { token, again } });
    setBusy(false);
    if (data) setAnswer(data);
    else setProblem({ code: errorCode(error), again });
  };
  const notMine = token.startsWith("n");
  const wrong = problem ? <ProblemNotice code={problem.code} text={apiErrorText(t, problem.code)} busy={busy} {...(isConnectionProblem(problem.code) ? { retry: () => void press(problem.again) } : {})} /> : null;
  if (!answer) {
    return (
      <div className="space-y-4" data-order-emails="asks">
        <p className={WORDS}>{notMine ? w.notMineAsk : w.stopAsk}</p>
        {wrong}
        <button type="button" disabled={busy} className={BUTTON} onClick={() => void press(false)}>{notMine ? w.notMineButton : w.stop}</button>
      </div>
    );
  }
  const said = answer.emails ? w.again : answer.can_undo ? w.ended : w.notMine;
  return (
    <div className="space-y-4" data-order-emails={answer.emails ? "on" : "off"}>
      <DoneLine key={said} words={said} className={WORDS} />
      {wrong}
      {!answer.emails && answer.can_undo ? <button type="button" disabled={busy} className={BUTTON_QUIET} onClick={() => void press(true)}>{w.undo}</button> : null}
    </div>
  );
}
