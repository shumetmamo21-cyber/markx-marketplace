import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { EmailSignInForm } from "@/components/EmailForms";
import { SignInForm } from "@/components/SignInForm";
import { SignOutButton } from "@/components/SignOutButton";
import { TelegramSignIn } from "@/components/TelegramSignIn";
import { turnstileSiteKey } from "@/lib/bot-check";
import { shownAs, signInWords } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { safeNext } from "@/lib/safe-next";
import { getGuestCheckoutTerms, getMe, getSignInMethods } from "@/lib/session";

export const metadata: Metadata = { robots: { index: false } };

export default async function SignInPage({ params, searchParams }: PageProps<"/[lang]/sign-in">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const next = safeNext((await searchParams).next, `/${lang}/orders`);
  // Sent here to sign in before applying to sell.
  const selling = next === `/${lang}/seller`;
  const me = await getMe();
  // One sign-in page for everyone (D-119, the founder's decision that
  // replaces SI-1): email and password first, Telegram second; the SMS code
  // only while the server has SMS switched on, as a backup.
  const methods = me ? null : await getSignInMethods();
  // No account at all: a visitor may order as a guest (C-07, D-108).
  const guest = me ? null : await getGuestCheckoutTerms();
  const keep = next === `/${lang}/orders` ? "" : `?next=${encodeURIComponent(next)}`;
  const e = t.email;
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{me ? t.nav.account : t.auth.title}</h1>
      {me ? (
        <div className="space-y-4 rounded-card border border-line bg-white p-5">
          <p className="break-words">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p>
          <p className="flex flex-wrap gap-3">
            <Link href={`/${lang}/orders`} className="inline-flex min-h-12 items-center rounded-card bg-highland text-white px-5 font-bold">{t.nav.orders}</Link>
            <Link href={`/${lang}/account`} className="inline-flex min-h-12 items-center rounded-card border border-highland px-4 font-semibold">{t.account.title}</Link>
            <SignOutButton label={t.auth.signOut} home={`/${lang}`} />
          </p>
        </div>
      ) : (
        <>
          {methods?.email ? (
            <section aria-labelledby="email-sign-in" className="space-y-4 rounded-card border border-line bg-white p-5">
              <h2 id="email-sign-in" className="sr-only">{e.continue}</h2>
              <p className="text-slate">{methods.telegram ? e.lead : e.leadEmailOnly}</p>
              <EmailSignInForm lang={lang} t={{ email: signInWords(e), apiErrors: t.apiErrors }} next={next} />
            </section>
          ) : null}
          {methods?.telegram ? (
            <>
              {methods.email ? <p className="text-center font-semibold text-slate">{e.or}</p> : <p className="text-slate">{t.auth.leadTelegram}</p>}
              <TelegramSignIn lang={lang} t={{ auth: t.auth, apiErrors: t.apiErrors }} next={next} label={e.continueTelegram} quiet={methods.email} />
              {/* MarkX cannot tell that a Telegram account it has never seen
                  belongs to someone with an email account: a Telegram sign-in
                  then makes a new account. Said before it happens (D-119). */}
              {methods.email ? <p className="text-sm text-slate">{e.telegramEmailNote}</p> : null}
            </>
          ) : null}
          {methods?.email ? (
            <p className="flex flex-wrap items-center gap-x-2">
              <span>{e.newHere}</span>
              <Link href={`/${lang}/register${keep}`} className="inline-flex min-h-12 items-center font-bold text-pine underline">{e.createAccount}</Link>
            </p>
          ) : null}
          {methods?.sms ? (
            <section aria-labelledby="sms-sign-in" className="space-y-3">
              <h2 id="sms-sign-in" className={methods.telegram || methods.email ? "pt-2 text-lg font-bold" : "sr-only"}>{t.auth.orSms}</h2>
              <p className="text-slate">{t.auth.lead}</p>
              <SignInForm
                lang={lang}
                t={t.auth}
                next={next}
                dev={process.env.NODE_ENV !== "production"}
                // The public Turnstile site key, read when the page is served (D-085);
                // none while the check is switched off (D-111).
                // The secret key is never here: only the API holds it.
                siteKey={turnstileSiteKey()}
              />
            </section>
          ) : null}
          {!methods?.email && !methods?.telegram && !methods?.sms ? <p role="alert" className="font-semibold">{t.auth.unavailable}</p> : null}
          {guest?.enabled ? (
            <section aria-labelledby="guest-order" className="space-y-2 pt-2">
              <h2 id="guest-order" className="font-bold">{t.guest.noTelegram}</h2>
              <Link href={`/${lang}/checkout/guest`} className="inline-flex min-h-12 items-center rounded-card border border-highland px-4 font-semibold">{t.guest.orderAsGuest}</Link>
            </section>
          ) : null}
        </>
      )}
      {/* "Sell on MarkX" (D-118): signing in comes first, then the application,
          which staff review before a shop opens. */}
      {me && me.sellers.length ? null : (
        <section aria-labelledby="sell" className="space-y-2 rounded-card border border-line bg-mint p-4">
          <h2 id="sell" className="font-bold">{t.nav.sell}</h2>
          <p className="text-slate">{me ? t.account.sellLead : selling ? t.auth.sellNext : t.auth.sellLead}</p>
          {/* The application itself asks a visitor to sign in first, and brings
              them back to it afterwards. */}
          {selling && !me ? null : (
            <Link href={`/${lang}/seller`} prefetch={false} className="inline-flex min-h-12 items-center rounded-card border border-highland bg-white px-4 font-semibold">{t.account.becomeSeller}</Link>
          )}
        </section>
      )}
    </div>
  );
}
