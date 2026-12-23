"use client";

import Link from "next/link";
import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { forgetLink } from "@/lib/email-link";
import { apiErrorText, type ErrorTexts, type Locale, type Messages } from "@/lib/i18n";
import { BUTTON } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { useEmailLink } from "./EmailLinks";
import { ProblemNotice } from "./Resilience";

/** The button behind the link in the email about a Telegram account that is
 * being taken off (D-135). Opening the page does nothing: mail programs open
 * links on their own. Nobody has to be signed in. */
export function KeepTelegram({ lang, t }: { lang: Locale; t: ErrorTexts & { telegramOff: Messages["telegramOff"] } }) {
  const w = t.telegramOff;
  const token = useEmailLink("keep_telegram");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  if (done) {
    return (
      <div className="space-y-3">
        <DoneLine words={w.kept} />
        <p>{w.keptNext}</p>
        <Link href={`/${lang}/forgot-password`} className={BUTTON}>{w.newPassword}</Link>
      </div>
    );
  }
  if (token === null && !problem) return <p>{w.noLink}</p>;
  const keep = async () => {
    if (!token) return;
    setBusy(true);
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/auth/telegram/removal/call-back", { body: { token } });
    setBusy(false);
    if (error) {
      const code = errorCode(error);
      if (code === "telegram_recall_invalid") forgetLink(window, "keep_telegram");
      return setProblem({ code, text: apiErrorText(t, code) });
    }
    forgetLink(window, "keep_telegram");
    setDone(true);
  };
  return (
    <div className="space-y-3">
      <p>{w.keepLead}</p>
      {token ? <button type="button" disabled={busy} onClick={() => void keep()} className={BUTTON}>{w.keep}</button> : null}
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={token ? () => void keep() : undefined} busy={busy} /> : null}
    </div>
  );
}
