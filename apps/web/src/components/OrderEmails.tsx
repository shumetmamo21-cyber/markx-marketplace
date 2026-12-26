"use client";

import { useCallback, useEffect, useState } from "react";

import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { BUTTON_QUIET } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";

type Answer = { emails: boolean; can_undo: boolean } | { code: string } | "none" | null;

/** One press in an email about an order without an account (D-167) ends these emails: opening the
 * page is that press, and there is no second one. What stands after the "#" never reaches a server
 * with the page; it is taken out of the address at once. "No more" can be taken back here. */
export function OrderEmails({ t }: { t: ErrorTexts & Pick<Messages, "orderEmails"> }) {
  const w = t.orderEmails;
  const [token, setToken] = useState("");
  const [answer, setAnswer] = useState<Answer>(null);
  const ask = useCallback(async (which: string, again: boolean) => {
    const { data, error } = await browserApi.POST("/api/v1/guest-orders/emails", { body: { token: which, again } });
    setAnswer(data ?? { code: errorCode(error) });
  }, []);
  useEffect(() => {
    const read = () => {
      const found = /^#([sn]\.[0-9a-f]{32}\.[0-9a-f]{64})/.exec(window.location.hash)?.[1];
      if (!found) return false;
      window.history.replaceState(null, "", window.location.pathname);
      setToken(found);
      void ask(found, false);
      return true;
    };
    // Without a link in the address the page says what it is for.
    const first = setTimeout(() => {
      if (!read()) setAnswer((now) => now ?? "none");
    }, 0);
    window.addEventListener("hashchange", read);
    return () => {
      clearTimeout(first);
      window.removeEventListener("hashchange", read);
    };
  }, [ask]);

  if (!answer) return <p role="status">{w.working}</p>;
  if (answer === "none") return <p>{w.none}</p>;
  if ("code" in answer) {
    return <ProblemNotice code={answer.code} text={apiErrorText(t, answer.code)} {...(isConnectionProblem(answer.code) ? { retry: () => void ask(token, false) } : {})} />;
  }
  return (
    <div className="space-y-4" data-order-emails={answer.emails ? "on" : "off"}>
      <p role="status" className="text-lg font-semibold">{answer.emails ? w.again : answer.can_undo ? w.ended : w.notMine}</p>
      {!answer.emails && answer.can_undo ? <button type="button" className={BUTTON_QUIET} onClick={() => void ask(token, true)}>{w.undo}</button> : null}
    </div>
  );
}
