"use client";

import { useState } from "react";

import { ProblemNotice } from "@/components/Resilience";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";

// Account recovery for staff who handle cases (D-119): find an account by
// its email address, check who you are speaking to, then make a one-time
// code the person enters with a new password. The API logs every search and
// every code, refuses your own account, staff accounts and the accounts of
// your own shops (the not-your-own-shop rule), and never stores the code:
// it is shown here once.

type T = Pick<Messages, "admin" | "apiErrors">;
type Found = components["schemas"]["AccountLookupOut"];
type Code = components["schemas"]["RecoveryCodeOut"];
type Problem = { code: string; text: string } | null;

const field = "min-h-12 w-full rounded-card border border-line bg-white px-3";
const button = "min-h-12 rounded-card bg-highland px-5 font-bold text-white disabled:opacity-60";

export function AccountRecovery({ lang, t }: { lang: Locale; t: T }) {
  const a = t.admin;
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<Found | null>(null);
  const [code, setCode] = useState<Code | null>(null);
  const [problem, setProblem] = useState<Problem>(null);
  const fail = (error: unknown) => setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });

  async function makeCode(account: Found) {
    setBusy(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/admin/accounts/{user_id}/recovery-code", { params: { path: { user_id: account.user_id } } });
    setBusy(false);
    if (error || !data) return fail(error);
    setCode(data);
  }

  return (
    <div className="space-y-4">
      <form
        className="space-y-3 rounded-card border border-line bg-white p-4"
        onSubmit={async (event) => {
          event.preventDefault();
          const email = String(new FormData(event.currentTarget).get("email") ?? "");
          setBusy(true);
          setProblem(null);
          setFound(null);
          setCode(null);
          // The address goes in the body, never in the address bar or a log line.
          const { data, error } = await browserApi.POST("/api/v1/admin/accounts/lookup", { body: { email } });
          setBusy(false);
          if (error || !data) return fail(error);
          setFound(data);
        }}
      >
        <label className="block space-y-1">
          <span className="block text-sm font-semibold">{a.accountsEmail}</span>
          <input name="email" type="email" inputMode="email" autoComplete="off" autoCapitalize="none" spellCheck={false} required maxLength={320} className={field} />
        </label>
        <button type="submit" disabled={busy} className={button}>{a.accountsFind}</button>
      </form>

      {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null}

      {found ? (
        <section aria-labelledby="found-account" className="space-y-3 rounded-card border border-line bg-white p-4">
          <h2 id="found-account" className="break-all text-lg font-bold">{found.email}</h2>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt className="font-semibold">{a.accountsName}</dt>
            <dd>{found.name ?? "—"}</dd>
            <dt className="font-semibold">{a.accountsPhone}</dt>
            <dd>{found.phone_masked ?? a.accountsNoPhone}</dd>
            <dt className="font-semibold">{a.accountsTelegram}</dt>
            <dd>{found.telegram_connected ? a.accountsTelegramYes : a.accountsTelegramNo}</dd>
            <dt className="font-semibold">{a.accountsCreated}</dt>
            <dd>{formatDateTime(found.created_at, lang)}</dd>
            <dt className="font-semibold">{a.accountsShops}</dt>
            <dd>{found.shops.length ? found.shops.join(", ") : a.accountsNoShops}</dd>
          </dl>
          {found.is_staff ? <p className="font-semibold text-clay">{a.accountsIsStaff}</p> : null}
          {found.open_code_expires_at && !code ? <p className="text-sm text-slate">{fill(a.accountsOpenCode, { time: formatDateTime(found.open_code_expires_at, lang) })}</p> : null}
          {found.is_staff || code ? null : (
            <button type="button" disabled={busy} onClick={() => void makeCode(found)} className={button}>{a.accountsMakeCode}</button>
          )}
          {code ? (
            <div role="status" className="space-y-2 rounded-card border border-highland bg-mint p-4">
              <p className="font-semibold">{fill(a.accountsCodeLead, { time: formatDateTime(code.expires_at, lang) })}</p>
              <p className="font-mono text-3xl font-bold tracking-[0.3em] text-pine" data-recovery-code="">{code.code}</p>
              <p className="text-sm">{a.accountsCodeNext}</p>
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
