"use client";

import Link from "next/link";
import { useEffect, useEffectEvent, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { forgetLink } from "@/lib/email-link";
import { formatDateTime } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { BUTTON } from "@/lib/ui";

import { DoneLine } from "../DoneLine";
import { useEmailLink } from "../EmailLinks";
import { ProblemNotice } from "../Resilience";
import { SignOutButton } from "../SignOutButton";
import { type KeyTexts, NewAuthenticator } from "./StaffKeys";

// Where the link leads that somebody of the staff was given because they lost the
// authenticator (D-151). They sign in with their own Telegram account, type their staff
// password, and set up a new one. The link stays in this tab through signing in, and is sent
// to the API only in the body of a call.

type T = KeyTexts & { signIn: string; signOut: string; staffNeedTelegram: string; oneMoment: string };

export function LostAuthenticator({ lang, t, signedIn }: { lang: Locale; t: T; signedIn: boolean }) {
  const k = t.staffKeys;
  const token = useEmailLink("authenticator");
  const [until, setUntil] = useState<{ of: string; time: string } | null>(null);
  const [problem, setProblem] = useState<{ of: string; code: string; text: string } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [asks, setAsks] = useState(0);
  const here = `/${lang}/admin/new-authenticator`;
  const refused = (of: string, code: string) => {
    if (code === "authenticator_link_ended") forgetLink(window, "authenticator");
    setProblem({ of, code, text: apiErrorText(t, code) });
  };
  const answered = useEffectEvent((of: string, time: string | undefined, error: unknown) => {
    if (time) setUntil({ of, time });
    else refused(of, errorCode(error));
  });
  useEffect(() => {
    if (!token || !signedIn) return;
    let wanted = true;
    void browserApi.POST("/api/v1/me/staff-authenticator/view", { body: { token } }).then(({ data, error }) => {
      if (wanted) answered(token, data?.expires_at, error);
    });
    return () => {
      wanted = false;
    };
  }, [token, signedIn, asks]);

  if (done && (!token || token === done)) {
    return (
      <div className="space-y-4" data-finished="">
        <DoneLine words={k.linkDone} />
        <Link href={`/${lang}/admin/sign-in`} className={`${BUTTON} max-w-full wrap-anywhere`}>{k.toStaff}</Link>
      </div>
    );
  }
  if (token === undefined) return <p>{t.oneMoment}</p>;
  if (problem?.code === "staff_telegram_required") {
    return (
      <div className="space-y-4">
        <p className="font-semibold">{t.staffNeedTelegram}</p>
        <SignOutButton label={t.signOut} home={here} />
      </div>
    );
  }
  if (problem && (!token || token === problem.of)) {
    const again = problem.code === "authenticator_link_ended" ? undefined : () => { setProblem(null); setAsks((n) => n + 1); };
    return <ProblemNotice code={problem.code} text={problem.text} retry={again} />;
  }
  if (token === null) return <p data-no-link="">{k.noLink}</p>;
  if (!signedIn) {
    return (
      <div className="space-y-4" data-sign-in-first="">
        <p>{k.signInFirst}</p>
        <Link href={`/${lang}/sign-in?next=${encodeURIComponent(here)}`} className={`${BUTTON} max-w-full wrap-anywhere`}>{t.signIn}</Link>
      </div>
    );
  }
  if (until?.of !== token) return <p>{t.oneMoment}</p>;
  return (
    <div className="space-y-4">
      <p>{k.pageLead}</p>
      <p className="text-sm text-slate">{fill(k.linkUntil, { time: formatDateTime(until.time, lang) })}</p>
      <NewAuthenticator
        key={token}
        lang={lang}
        t={t}
        withCode={false}
        begin={(password) => browserApi.POST("/api/v1/me/staff-authenticator/begin", { body: { token, password } })}
        confirm={async (totp_code) => {
          const answer = await browserApi.POST("/api/v1/me/staff-authenticator/confirm", { body: { token, totp_code } });
          if (!answer.error) {
            forgetLink(window, "authenticator");
            setDone(token);
          }
          return answer;
        }}
        done={null}
        over={(code) => { if (code === "authenticator_link_ended") refused(token, code); }}
      />
    </div>
  );
}
