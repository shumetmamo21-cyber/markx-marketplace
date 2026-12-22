import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { RecoverForm } from "@/components/EmailForms";
import { ForgotForm } from "@/components/EmailLinks";
import { TelegramSignIn } from "@/components/TelegramSignIn";
import { serverApi } from "@/lib/api/server";
import { turnstileSiteKey } from "@/lib/bot-check";
import { forgotWords, recoverWords } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getEmailOffer, getMe, getSignInMethods } from "@/lib/session";

export const metadata: Metadata = { robots: { index: false } };

async function supportContact(): Promise<string | null> {
  try {
    const api = await serverApi();
    const { data } = await api.GET("/api/v1/help", {});
    return data?.support_contact || null;
  } catch {
    return null; // the page still says how to recover; the contact is on Help
  }
}

// "Forgot password" (D-119). The person recovers through their own Telegram
// account, or through MarkX staff, who give a one-time code after checking
// who they are. Where this server sends email (D-122), a link by email comes
// before both; where it does not, the page is as it was and says so. Every
// way is said plainly.
export default async function ForgotPasswordPage({ params }: PageProps<"/[lang]/forgot-password">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const [me, methods, contact, offer] = await Promise.all([getMe(), getSignInMethods(), supportContact(), getEmailOffer()]);
  const e = t.email;
  const byEmail = offer.on && methods.email;
  const account = `/${lang}/account#sign-in-ways`;
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{e.forgotTitle}</h1>
      <p className="text-slate">{byEmail ? e.forgotLeadEmail : e.forgotLead}</p>

      {byEmail ? (
        <section aria-labelledby="way-email" className="space-y-3 rounded-card border border-line bg-white p-5">
          <h2 id="way-email" className="text-lg font-bold">{e.wayEmailTitle}</h2>
          <p>{fill(e.wayEmailText, { minutes: offer.reset_minutes })}</p>
          <ForgotForm
            lang={lang}
            t={{ email: forgotWords(e), apiErrors: t.apiErrors }}
            minutes={offer.reset_minutes}
            // The public Turnstile site key (D-085), none while the check is off (D-111).
            siteKey={turnstileSiteKey()}
          />
        </section>
      ) : null}

      <section aria-labelledby="way-telegram" className="space-y-3 rounded-card border border-line bg-white p-5">
        <h2 id="way-telegram" className="text-lg font-bold">{byEmail ? e.wayTelegramSecond : e.wayTelegramTitle}</h2>
        <p>{e.wayTelegramText}</p>
        {me ? (
          <Link href={account} className="inline-flex min-h-12 items-center rounded-card bg-highland px-5 font-bold text-white">{t.account.title}</Link>
        ) : methods.telegram ? (
          <TelegramSignIn lang={lang} t={{ auth: t.auth, apiErrors: t.apiErrors }} next={account} label={e.continueTelegram} quiet />
        ) : (
          <p className="font-semibold text-slate">{byEmail ? e.telegramUnavailableOther : e.telegramUnavailable}</p>
        )}
      </section>

      <section aria-labelledby="way-staff" className="space-y-3 rounded-card border border-line bg-white p-5">
        <h2 id="way-staff" className="text-lg font-bold">{byEmail ? e.wayStaffThird : e.wayStaffTitle}</h2>
        <p>{e.wayStaffText}</p>
        {contact ? (
          <p>
            {e.contactLead} <strong className="break-words">{contact}</strong>
          </p>
        ) : (
          <p className="text-slate">{e.contactNone}</p>
        )}
        <h3 className="pt-2 font-bold">{e.codeTitle}</h3>
        {methods.email ? (
          <RecoverForm lang={lang} t={{ email: recoverWords(e), apiErrors: t.apiErrors }} minLength={methods.password_min_length} />
        ) : (
          <p role="alert" className="font-semibold">{t.auth.unavailable}</p>
        )}
      </section>

      <p>
        <Link href={`/${lang}/sign-in`} className="inline-flex min-h-12 items-center font-semibold text-pine underline">{e.backToSignIn}</Link>
      </p>
    </div>
  );
}
