"use client";

import Link from "next/link";
import { type ReactNode, useEffect, useEffectEvent, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { forgetLink } from "@/lib/email-link";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { BUTTON } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { useEmailLink } from "../EmailLinks";
import { ProblemNotice } from "../Resilience";
import { AnotherAccount, type AnotherWords } from "./AnotherAccount";
import { ForgottenPassword, type KeyTexts, NewAuthenticator } from "./StaffKeys";

// Where the link leads that somebody of the staff was given because they lost the
// authenticator (D-151), forgot the staff password, or both (D-158). They sign in with their
// own Telegram account, give what they have not lost, and set up the rest. The link stays in this tab through signing in, and is sent
// to the API only in the body of a call.

type View = components["schemas"]["AuthenticatorLinkViewOut"];
type Lost = View["lost"];
type T = KeyTexts & { another: AnotherWords; signIn: string; staffNeedTelegram: string; oneMoment: string };

//
// When the link does not work for the account that is open, it may belong to another one: the
// page says which account is open, and the link stays, so that it works after the change
// without being opened again (D-160). Why it does not work MarkX says to nobody.

/** `who`: the account that is open, or null. `telegram`: the sign-in with Telegram, where this
 * server has it. */
export function LostAuthenticator({ lang, t, who, telegram }: { lang: Locale; t: T; who: string | null; telegram: ReactNode }) {
  const k = t.staffKeys;
  const signedIn = who !== null;
  const token = useEmailLink("authenticator");
  const [until, setUntil] = useState<{ of: string; time: string; lost: Lost } | null>(null);
  /** `mine`: it had opened for this account before, so it is of no other one. */
  const [problem, setProblem] = useState<{ of: string; code: string; text: string; sent?: boolean; mine?: boolean } | null>(null);
  const [done, setDone] = useState<{ of: string; lost: Lost } | null>(null);
  const [asks, setAsks] = useState(0);
  const here = `/${lang}/admin/new-authenticator`;
  /** `sent`: after a last step, whose answer before may have been lost on the way. */
  const refused = (of: string, code: string, sent = false) => {
    if (sent && code === "authenticator_link_ended") forgetLink(window, "authenticator");
    setProblem({ of, code, text: apiErrorText(t, code), sent, mine: sent });
  };
  const answered = useEffectEvent((of: string, view: View | undefined, error: unknown) => {
    if (view) setUntil({ of, time: view.expires_at, lost: view.lost });
    else refused(of, errorCode(error));
  });
  useEffect(() => {
    if (!token || !signedIn) return;
    let wanted = true;
    void browserApi.POST("/api/v1/me/staff-authenticator/view", { body: { token } }).then(({ data, error }) => {
      if (wanted) answered(token, data, error);
    });
    return () => {
      wanted = false;
    };
  }, [token, signedIn, asks]);

  if (done && (!token || token === done.of)) {
    return (
      <div className="space-y-4" data-finished="">
        <DoneLine words={{ authenticator: k.linkDone, password: k.linkDonePassword, both: k.linkDoneBoth }[done.lost]} />
        <Link href={`/${lang}/admin/sign-in`} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.toStaff}</Link>
      </div>
    );
  }
  if (token === undefined) return <p>{t.oneMoment}</p>;
  if (problem?.code === "staff_telegram_required") {
    return (
      <div className="space-y-4">
        <p className="font-semibold">{t.staffNeedTelegram}</p>
        <AnotherAccount who={who ?? ""} home={here} t={t.another} email />
      </div>
    );
  }
  if (problem && (!token || token === problem.of)) {
    const again = problem.code === "authenticator_link_ended" ? undefined : () => { setProblem(null); setAsks((n) => n + 1); };
    return (
      <div className="space-y-4">
        {problem.code === "authenticator_link_ended" && who !== null && !problem.mine ? <AnotherAccount who={who} home={here} t={t.another} link /> : null}
        <ProblemNotice code={problem.code} text={problem.text} retry={again} />
        {problem.sent ? (
          <>
            <p>{k.perhapsDone}</p>
            <Link href={`/${lang}/admin/sign-in`} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.toStaff}</Link>
          </>
        ) : null}
      </div>
    );
  }
  if (token === null) return <p data-no-link="">{k.noLink}</p>;
  if (!signedIn) {
    return (
      <div className="space-y-4" data-sign-in-first="">
        <p>{k.signInFirst}</p>
        {telegram ? (
          <>
            <p className="text-sm text-slate">{t.another.twoNumbers}</p>
            {telegram}
          </>
        ) : (
          <Link href={`/${lang}/sign-in?next=${encodeURIComponent(here)}`} className={`${BUTTON} max-w-full wrap-anywhere`}>{t.signIn}</Link>
        )}
      </div>
    );
  }
  if (until?.of !== token) return <p>{t.oneMoment}</p>;
  const { lost } = until;
  /** The link is used up: it goes, and the page says how to go on. */
  const over = <A extends { error?: unknown }>(answer: A): A => {
    if (!answer.error) {
      forgetLink(window, "authenticator");
      setDone({ of: token, lost });
    } else if (errorCode(answer.error) === "authenticator_link_ended") refused(token, "authenticator_link_ended", true);
    return answer;
  };
  return (
    <div className="space-y-4" data-link-for={lost}>
      <p>{{ authenticator: k.pageLead, password: k.pageLeadPassword, both: k.pageLeadBoth }[lost]}</p>
      <p className="text-sm text-slate">{fill(k.linkUntil, { time: formatDateTime(until.time, lang) })}</p>
      {lost === "password" ? (
        <ForgottenPassword key={token} t={t} change={async (totp_code, new_password) => over(await browserApi.POST("/api/v1/me/staff-authenticator/password", { body: { token, totp_code, new_password } }))} />
      ) : (
        <NewAuthenticator
          key={token}
          lang={lang}
          t={t}
          withCode={false}
          both={lost === "both"}
          begin={(password) => browserApi.POST("/api/v1/me/staff-authenticator/begin", { body: { token, ...(lost === "both" ? {} : { password }) } })}
          confirm={async (totp_code, new_password) => over(await browserApi.POST("/api/v1/me/staff-authenticator/confirm", { body: { token, totp_code, ...(lost === "both" ? { new_password } : {}) } }))}
          done={null}
          over={(code) => { if (code === "authenticator_link_ended") setProblem((now) => now ?? { of: token, code, text: apiErrorText(t, code), mine: true }); }}
        />
      )}
    </div>
  );
}
