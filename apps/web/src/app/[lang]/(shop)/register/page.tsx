import { notFound, redirect } from "next/navigation";

import { RegisterForm } from "@/components/EmailForms";
import { GoogleButton } from "@/components/google/GoogleButton";
import { PageLink } from "@/components/PageLink";
import { rulesShown } from "@/components/RulesSentence";
import { TelegramSignIn } from "@/components/TelegramSignIn";
import { accountHref } from "@/lib/account-parts";
import { turnstileSiteKey } from "@/lib/bot-check";
import { registerWords, shownAs } from "@/lib/email-sign-in";
import { googleWords } from "@/lib/google";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { safeNext } from "@/lib/safe-next";
import { getEmailOffer, getSignedIn, getSignInMethods, googleOpens, isInside } from "@/lib/session";
import { titled } from "@/lib/title";
import { BUTTON, CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/register">) => titled(params, (t) => t.email.registerTitle);

// One registration page for everyone (D-119): name, email and password, or
// Telegram, which makes the account itself. A seller is this same account,
// once MarkX staff approve the shop. The API refuses a second account for
// someone already signed in.
export default async function RegisterPage({ params, searchParams }: PageProps<"/[lang]/register">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const next = safeNext((await searchParams).next, `/${lang}/account`);
  const me = await getSignedIn();
  // On a page inside Telegram that very Telegram account makes the account (D-202), with one press.
  if (!me && (await isInside())) redirect(`/${lang}/sign-in?next=${encodeURIComponent(next)}`);
  const [methods, offer] = me ? [null, null] : await Promise.all([getSignInMethods(), getEmailOffer()]);
  const keep = next === `/${lang}/account` ? "" : `?next=${encodeURIComponent(next)}`;
  const e = t.email;
  // One sentence for whoever makes an account, once the founder has published it (D-153).
  const rules = await rulesShown(lang, t);
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{e.registerTitle}</h1>
      {me ? (
        <div className={`${CARD} space-y-4 p-5`}>
          <p>{e.signedInAlready}</p>
          <p className="break-words">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p>
          <PageLink href={accountHref(lang, "menu")} className={BUTTON}>{t.account.title}</PageLink>
        </div>
      ) : methods?.email ? (
        <>
          <p className="text-slate">{e.registerLead}</p>
          {/* Everyone who signed in before D-119 did so with Telegram, and
              nothing here can tell that this form is theirs: a new account
              made here would be a second one. Said before the form. */}
          {methods.telegram ? <p className="rounded-card border border-line bg-mint p-3 text-sm">{e.registerTelegramUsers}</p> : null}
          <section aria-labelledby="register" className={`${CARD} space-y-4 p-5`}>
            <h2 id="register" className="sr-only">{e.create}</h2>
            <RegisterForm
              lang={lang}
              t={{ email: registerWords(e), apiErrors: t.apiErrors }}
              next={next}
              minLength={methods.password_min_length}
              // The public Turnstile site key (D-085), none while the check is off (D-111).
              siteKey={turnstileSiteKey()}
              telegram={methods.telegram}
              emailOn={offer.on}
              {...rules}
            />
          </section>
          {methods.telegram ? (
            <>
              <p className="text-center font-semibold text-slate">{e.or}</p>
              <TelegramSignIn lang={lang} t={{ auth: t.auth, apiErrors: t.apiErrors, telegramCode: t.telegramCode }} next={next} label={e.continueTelegram} quiet {...rules} />
            </>
          ) : null}
          {methods.google && (await googleOpens()) ? <GoogleButton lang={lang} t={{ apiErrors: t.apiErrors, google: googleWords(t) }} next={next} /> : null}
          <p className="flex flex-wrap items-center gap-x-2">
            <span>{e.haveAccount}</span>
            <PageLink href={`/${lang}/sign-in${keep}`} className="inline-flex min-h-12 items-center font-bold text-pine underline">{e.signInInstead}</PageLink>
          </p>
        </>
      ) : (
        <p role="alert" className="font-semibold">{t.auth.unavailable}</p>
      )}
    </div>
  );
}
