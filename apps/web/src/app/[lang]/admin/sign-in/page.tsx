import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { AFTER, AnotherAccount, anotherWords } from "@/components/admin/AnotherAccount";
import { StaffSignInForm } from "@/components/admin/StaffSignInForm";
import { StaffStepForm } from "@/components/admin/StaffStepForm";
import { rulesShown } from "@/components/RulesSentence";
import { TelegramSignIn } from "@/components/TelegramSignIn";
import { Wordmark } from "@/components/Wordmark";
import { shownAs } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { ONLY_MARKX } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { getMe, getSignInMethods } from "@/lib/session";
import { staffNext, staffSignIn } from "@/lib/staff-next";

export const metadata: Metadata = { ...ONLY_MARKX, robots: { index: false, follow: false } };

// Staff sign in with Telegram, then add their existing second step: the
// password and the authenticator code (D-101, decision SI-1). Phone,
// password and code without Telegram only while SMS is switched on, as the
// backup (P-101-8). Staff keep this stronger sign-in, unchanged, when
// email and password come for everyone (D-119): the API refuses the staff
// step on a session signed in with a password, and this page says why.
//
// Whoever is signed in reads with which account, and that it must be the Telegram account of
// the staff account; one press leads to another one and back to this place (D-160). It says
// the same to everybody, staff or not.
//
// Whoever came by a button in Telegram or an email goes on to the page it names (D-150).
export default async function StaffSignInPage({ params, searchParams }: PageProps<"/[lang]/admin/sign-in">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const asked = await searchParams;
  const next = staffNext(asked.next, lang);
  const here = staffSignIn(next, lang);
  const t = await getMessages(lang);
  const rules = await rulesShown(lang, t);
  const me = await getMe();
  if (me?.session_kind === "staff" && me.staff) redirect(next);
  const methods = me ? null : await getSignInMethods();
  const k = t.staffKeys;
  const onlyTelegram = methods?.telegram === true && AFTER === `way=${asked.way}`;
  const who = me ? shownAs(me) : "";
  const forms = { admin: t.admin, apiErrors: t.apiErrors };
  const emailSession = me?.sign_in_method === "password" || me?.sign_in_method === "recovery_code" || me?.sign_in_method === "email_link" || me?.sign_in_method === "google";
  return (
    <main id="main" className="mx-auto max-w-sm space-y-5 px-4 py-12">
      <Wordmark label={t.brand.tagline} />
      <h1 className="text-2xl font-extrabold">{me ? t.admin.stepTitle : t.admin.signInTitle}</h1>
      {me && emailSession ? (
        <>
          <p className="font-semibold">{t.email.staffNeedTelegram}</p>
          <AnotherAccount who={who} home={here} t={anotherWords(k)} email />
        </>
      ) : me ? (
        <>
          <AnotherAccount who={who} home={here} t={anotherWords(k)} />
          <p className="text-slate">{t.admin.stepLead}</p>
          <StaffStepForm next={next} t={{ ...forms, apiErrors: { ...t.apiErrors, staff_credentials_invalid: fill(k.stepWrong, { who }) } }} />
          <p className="text-sm text-slate">{t.staffKeys.signInHelp}</p>
        </>
      ) : (
        <>
          {methods?.telegram ? (
            <>
              <p className="text-slate">{t.admin.signInLeadTelegram}</p>
              <p className="text-sm text-slate">{k.twoNumbers}</p>
              <TelegramSignIn lang={lang} t={{ auth: t.auth, apiErrors: t.apiErrors, telegramCode: t.telegramCode }} next={here} unknown={k.unknownTelegram} focused={onlyTelegram} {...rules} />
            </>
          ) : null}
          {methods?.staff_phone_password && !onlyTelegram ? (
            <section aria-labelledby="staff-phone-password" className="space-y-3">
              <h2 id="staff-phone-password" className={methods.telegram ? "pt-2 text-lg font-bold" : "sr-only"}>{t.admin.orPhonePassword}</h2>
              <p className="text-slate">{t.admin.signInLead}</p>
              <StaffSignInForm next={next} t={forms} />
              <p className="text-sm text-slate">{t.staffKeys.signInHelp}</p>
            </section>
          ) : null}
          {!methods?.telegram && !methods?.staff_phone_password ? <p role="alert" className="font-semibold">{t.auth.unavailable}</p> : null}
        </>
      )}
    </main>
  );
}
