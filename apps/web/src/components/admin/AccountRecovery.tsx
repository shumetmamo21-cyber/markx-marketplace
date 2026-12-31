"use client";

import { useEffect, useState } from "react";

import { ProblemNotice } from "@/components/Resilience";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, listed, type Locale, type Messages } from "@/lib/i18n";

// Account recovery for staff who handle cases (D-119, with the fixes of the
// outside review): find an account by its email address, then enter what the
// person says about one of the account's own orders (its code, one item, the
// day). The tool never shows a phone number or the answers: a phone number
// proves nothing (rule 2a of D-101). The API refuses accounts that have or
// had Telegram (they recover through it), accounts with no orders, staff
// accounts and the accounts of your own shops; it logs every step with your
// name. A code works only after the waiting period, and only once another
// member of staff approves it when there is one who can. It is shown once.

type T = Pick<Messages, "admin" | "apiErrors">;
type Found = components["schemas"]["AccountLookupOut"];
type Code = components["schemas"]["RecoveryCodeOut"];
type Waiting = components["schemas"]["AwaitingApprovalOut"];
type Problem = { code: string; text: string } | null;

const field = "min-h-12 w-full rounded-card border border-line bg-white px-3";
const button = "min-h-12 rounded-card bg-highland px-5 font-bold text-white disabled:opacity-60";
const quiet = "min-h-12 rounded-card border border-highland px-5 font-semibold disabled:opacity-60";

function refusalText(a: T["admin"], refusal: NonNullable<Found["refusal"]>): string {
  switch (refusal) {
    case "staff_account_not_recoverable":
      return a.accountsIsStaff;
    case "account_blocked":
      return a.accountsBlocked;
    case "recovery_through_telegram":
      return a.accountsThroughTelegram;
    case "recovery_no_history":
      return a.accountsNoHistory;
  }
}

export function AccountRecovery({ lang, t }: { lang: Locale; t: T }) {
  const a = t.admin;
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<Found | null>(null);
  const [code, setCode] = useState<Code | null>(null);
  const [problem, setProblem] = useState<Problem>(null);
  const [waiting, setWaiting] = useState<Waiting[] | null>(null);
  const [decided, setDecided] = useState<string | null>(null);
  const fail = (error: unknown) => setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
  const when = (iso: string) => formatDateTime(iso, lang);

  // The codes waiting for a second member of staff, on opening and after each step.
  async function loadWaiting() {
    const { data } = await browserApi.GET("/api/v1/admin/accounts/recovery-codes", {});
    if (data) setWaiting(data);
  }

  useEffect(() => {
    let live = true;
    browserApi.GET("/api/v1/admin/accounts/recovery-codes", {}).then(({ data }) => {
      if (live && data) setWaiting(data);
    });
    return () => {
      live = false;
    };
  }, []);

  async function lookUp(email: string) {
    // The address goes in the body, never in the address bar or a log line.
    const { data, error } = await browserApi.POST("/api/v1/admin/accounts/lookup", { body: { email } });
    if (error || !data) return fail(error);
    setFound(data);
  }

  async function makeCode(account: Found, form: FormData) {
    setBusy(true);
    setProblem(null);
    const body = {
      order_code: String(form.get("order_code") ?? ""),
      item: String(form.get("item") ?? ""),
      ordered_on: String(form.get("ordered_on") ?? ""),
    };
    const { data, error } = await browserApi.POST("/api/v1/admin/accounts/{user_id}/recovery-code", { params: { path: { user_id: account.user_id } }, body });
    setBusy(false);
    if (error || !data) {
      fail(error);
      // A wrong check is counted: show the new count.
      const { data: again } = await browserApi.POST("/api/v1/admin/accounts/lookup", { body: { email: account.email } });
      if (again) setFound(again);
      return;
    }
    setCode(data);
    void loadWaiting();
  }

  async function decide(item: Waiting, approve: boolean) {
    setBusy(true);
    setProblem(null);
    setDecided(null);
    const path = { params: { path: { code_id: item.code_id } } };
    const { error } = approve
      ? await browserApi.POST("/api/v1/admin/accounts/recovery-codes/{code_id}/approve", path)
      : await browserApi.POST("/api/v1/admin/accounts/recovery-codes/{code_id}/reject", path);
    setBusy(false);
    if (error) fail(error);
    else setDecided(approve ? a.accountsApproved : a.accountsRejected);
    void loadWaiting();
  }

  const request = found?.request ?? null;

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
          setDecided(null);
          await lookUp(email);
          setBusy(false);
        }}
      >
        <label className="block space-y-1">
          <span className="block text-sm font-semibold">{a.accountsEmail}</span>
          <input name="email" type="email" inputMode="email" autoComplete="off" autoCapitalize="none" spellCheck={false} required maxLength={320} className={field} />
        </label>
        <button type="submit" disabled={busy} className={button}>{a.accountsFind}</button>
      </form>

      {problem ? <ProblemNotice code={problem.code} text={problem.text} /> : null}
      {decided ? <p role="status" className="rounded-card border border-highland bg-mint p-3 font-semibold">{decided}</p> : null}

      {found ? (
        <section aria-labelledby="found-account" className="space-y-3 rounded-card border border-line bg-white p-4">
          <h2 id="found-account" className="break-all text-lg font-bold">{found.email}</h2>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt className="font-semibold">{a.accountsName}</dt>
            <dd>{found.name ?? "—"}</dd>
            <dt className="font-semibold">{a.accountsTelegram}</dt>
            <dd>{found.telegram_connected ? a.accountsTelegramYes : a.accountsTelegramNo}</dd>
            <dt className="font-semibold">{a.accountsCreated}</dt>
            <dd>{when(found.created_at)}</dd>
            <dt className="font-semibold">{a.accountsShops}</dt>
            <dd>{found.shops.length ? listed(found.shops, lang) : a.accountsNoShops}</dd>
          </dl>
          {found.wrong_checks > 0 ? <p className="font-semibold text-clay">{fill(a.accountsWrongChecks, { count: found.wrong_checks })}</p> : null}
          {request && !code ? (
            <p className="text-sm text-slate">
              {fill(a.accountsOpenCode, { made: when(request.requested_at), from: when(request.usable_from), until: when(request.expires_at) })}
              {request.needs_approval && !request.approved ? ` ${a.accountsOpenAwaiting}` : ""}
            </p>
          ) : null}
          {found.refusal ? <p className="font-semibold text-clay" data-recovery-refusal={found.refusal}>{refusalText(a, found.refusal)}</p> : null}
          {found.refusal || code ? null : (
            <form
              className="space-y-3 rounded-card border border-line p-3"
              onSubmit={(event) => {
                event.preventDefault();
                void makeCode(found, new FormData(event.currentTarget));
              }}
            >
              <h3 className="font-bold">{a.accountsCheckTitle}</h3>
              <p className="text-sm">{a.accountsCheckLead}</p>
              <label className="block space-y-1">
                <span className="block text-sm font-semibold">{a.accountsOrderCode}</span>
                <input name="order_code" autoComplete="off" autoCapitalize="characters" spellCheck={false} required maxLength={40} className={field} />
              </label>
              <label className="block space-y-1">
                <span className="block text-sm font-semibold">{a.accountsItem}</span>
                <input name="item" autoComplete="off" required maxLength={200} className={field} />
              </label>
              <label className="block space-y-1">
                <span className="block text-sm font-semibold">{a.accountsOrderedOn}</span>
                <input name="ordered_on" type="date" required className={field} />
              </label>
              <button type="submit" disabled={busy} className={button}>{a.accountsMakeCode}</button>
            </form>
          )}
          {code ? (
            <div role="status" className="space-y-2 rounded-card border border-highland bg-mint p-4">
              <p className="font-semibold">{fill(a.accountsCodeLead, { from: when(code.usable_from), until: when(code.expires_at) })}</p>
              <p className="break-all font-mono text-3xl font-bold tracking-[0.2em] text-pine" data-recovery-code="">{code.code}</p>
              <p className="text-sm">{a.accountsCodeWait}</p>
              {code.needs_approval ? <p className="text-sm font-semibold">{a.accountsCodeNeedsApproval}</p> : null}
              <p className="text-sm">{a.accountsCodeNext}</p>
            </div>
          ) : null}
        </section>
      ) : null}

      <section aria-labelledby="waiting-codes" className="space-y-3 rounded-card border border-line bg-white p-4">
        <h2 id="waiting-codes" className="text-lg font-bold">{a.accountsWaitingTitle}</h2>
        <p className="text-sm text-slate">{a.accountsWaitingLead}</p>
        {waiting && waiting.length === 0 ? <p className="text-sm">{a.accountsWaitingNone}</p> : null}
        <ul className="space-y-2">
          {(waiting ?? []).map((item) => (
            <li key={item.code_id} className="space-y-2 rounded-card border border-line p-3" data-waiting-code={item.code_id}>
              <p className="break-all font-semibold">{item.email}</p>
              <p className="text-sm">
                {fill(a.accountsWaitingItem, {
                  by: item.issued_by ?? a.accountsSomeone,
                  made: when(item.requested_at),
                  from: when(item.usable_from),
                  order: item.checked_order ?? "—",
                })}
              </p>
              {item.issued_by_you ? (
                <p className="text-sm text-slate">{a.accountsByYou}</p>
              ) : (
                <p className="flex flex-wrap gap-2">
                  <button type="button" disabled={busy} onClick={() => void decide(item, true)} className={button}>{a.accountsApprove}</button>
                  <button type="button" disabled={busy} onClick={() => void decide(item, false)} className={quiet}>{a.accountsReject}</button>
                </p>
              )}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
