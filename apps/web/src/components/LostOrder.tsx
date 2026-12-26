"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON, FIELD } from "@/lib/ui";

import { Note } from "./Note";
import { ProblemNotice } from "./Resilience";
import { LOST_ORDER_ACTION, TurnstileWidget } from "./TurnstileWidget";

/** "I lost my order" by email (D-167). The API gives one answer whether or not an order is kept at
 * the address, and so does this page. */
export function LostOrderForm({ lang, t, siteKey }: { lang: Locale; t: ErrorTexts & Pick<Messages, "keep" | "lostOrder">; siteKey?: string }) {
  const l = t.lostOrder;
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  return (
    <form
      method="post"
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        if (siteKey && !token) return setProblem({ code: "bot_check", text: l.robot });
        const email = String(new FormData(event.currentTarget).get("email") ?? "");
        setBusy(true);
        setSent(false);
        setProblem(null);
        const { error } = await browserApi.POST("/api/v1/guest-orders/lost", { body: { email, language: lang, ...(token ? { bot_token: token } : {}) } });
        if (siteKey) setRound((n) => n + 1); // a token is good once
        setBusy(false);
        if (error) {
          const code = errorCode(error);
          return setProblem({ code, text: apiErrorText(t, code) });
        }
        setSent(true);
      }}
    >
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{t.keep.address}</span>
        <input name="email" type="email" inputMode="email" autoComplete="email" required maxLength={320} className={FIELD} />
      </label>
      {siteKey ? <TurnstileWidget siteKey={siteKey} resetKey={round} onToken={setToken} action={LOST_ORDER_ACTION} /> : null}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} /> : null}
      <button type="submit" disabled={busy} className={BUTTON}>{busy ? t.keep.sending : l.send}</button>
      {sent ? <Note tone="good" strong role="status" className="font-semibold" data-lost-sent="">{l.sent}</Note> : null}
    </form>
  );
}
