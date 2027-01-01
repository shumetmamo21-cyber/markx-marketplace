import { notFound } from "next/navigation";

import { EmailSignInForm } from "@/components/EmailForms";
import { GoogleButton } from "@/components/google/GoogleButton";
import { PageLink } from "@/components/PageLink";
import { NobodyHere } from "@/components/phone/NobodyHere";
import { rulesShown } from "@/components/RulesSentence";
import { SignInForm } from "@/components/SignInForm";
import { SignOutButton } from "@/components/SignOutButton";
import { Late } from "@/components/telegram/Late";
import { TelegramSignIn } from "@/components/TelegramSignIn";
import { accountHref } from "@/lib/account-parts";
import { turnstileSiteKey } from "@/lib/bot-check";
import { shownAs, signInWords } from "@/lib/email-sign-in";
import { googleWords } from "@/lib/google";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { safeNext } from "@/lib/safe-next";
import { getGuestCheckoutTerms, getMe, getInsideTelegram, getSignInMethods, googleOpens, isInside } from "@/lib/session";
import { openShop } from "@/lib/shops";
import { titled } from "@/lib/title";
import { BUTTON, BUTTON_QUIET, CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/sign-in">) => titled(params, (t) => t.auth.title);

export default async function SignInPage({ params, searchParams }: PageProps<"/[lang]/sign-in">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const rules = await rulesShown(lang, t);
  const next = safeNext((await searchParams).next, `/${lang}/orders`);
  // Sent here to sign in before applying to sell.
  const selling = next === `/${lang}/seller`;
  const me = await getMe();
  // One sign-in page for everyone (D-119, the founder's decision that
  // replaces SI-1): email and password first, Telegram second; the SMS code
  // only while the server has SMS switched on, as a backup.
  const methods = me ? null : await getSignInMethods();
  // No account at all: a visitor may order as a guest (C-07, D-108).
  // On a page inside Telegram that very Telegram account is the way in (D-202).
  const inside = !me && methods?.telegram && (await isInside()) ? await getInsideTelegram() : null;
  const guest = me ? null : await getGuestCheckoutTerms();
  // Beside them (D-205), where the server has Google and this browser can open its page.
  const google = methods?.google === true && (await googleOpens());
  const keep = next === `/${lang}/orders` ? "" : `?next=${encodeURIComponent(next)}`;
  const e = t.email;
  // "Sell on MarkX" (D-118): signing in comes first, then the application, which staff review
  // before a shop opens. Whoever came to open a shop reads that first of all (D-179).
  const sell = me && openShop(me.sellers) ? null : (
    <section aria-labelledby="sell" className="space-y-2 rounded-card border border-line bg-mint p-4">
      <h2 id="sell" className={HEADING}>{selling && !me ? t.seller.applyTitle : t.nav.sell}</h2>
      <p className="text-slate">{me ? t.account.sellLead : selling ? t.auth.sellNext : t.auth.sellLead}</p>
      {/* The application itself asks a visitor to sign in first, and brings
          them back to it afterwards. */}
      {selling && !me ? null : (
        <PageLink href={`/${lang}/seller`} className={BUTTON_QUIET}>{t.account.becomeSeller}</PageLink>
      )}
      <p><PageLink href={`/${lang}/selling`} className={LINK}>{t.guide.link}</PageLink></p>
    </section>
  );
  const order = guest?.enabled ? (
    <section aria-labelledby="guest-order" className="space-y-2 pt-2">
      <h2 id="guest-order" className={HEADING}>{inside ? t.withoutTelegram.guest.noTelegram : t.guest.noTelegram}</h2>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <PageLink href={`/${lang}/checkout/guest`} className={BUTTON_QUIET}>{t.guest.orderAsGuest}</PageLink>
        <PageLink href={`/${lang}/lost-order`} className={LINK}>{t.lostOrder.link}</PageLink>
      </div>
    </section>
  ) : null;
  const byEmail = methods?.email ? (
    <section aria-labelledby="email-sign-in" className={`${CARD} space-y-4 p-5`}>
      <h2 id="email-sign-in" className="sr-only">{e.continue}</h2>
      <p className="text-slate">{google && methods.telegram ? e.leadGoogle : <>{methods.telegram ? e.lead : e.leadEmailOnly}</>}</p>
      <EmailSignInForm lang={lang} t={{ email: signInWords(e), apiErrors: t.apiErrors }} next={next} />
    </section>
  ) : null;
  return (
    <div className="mx-auto max-w-md space-y-5">
      {me ? null : <NobodyHere />}
      <h1 className="text-2xl font-extrabold">{me ? t.nav.account : t.auth.title}</h1>
      {selling && !me ? sell : null}
      {me ? (
        <div className={`${CARD} space-y-4 p-5`}>
          <p className="break-words">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p>
          <div className="flex flex-wrap gap-3">
            <PageLink href={`/${lang}/orders`} className={BUTTON}>{t.nav.orders}</PageLink>
            <PageLink href={accountHref(lang, "menu")} className={BUTTON_QUIET}>{t.account.title}</PageLink>
            <SignOutButton label={t.auth.signOut} home={`/${lang}`} />
          </div>
        </div>
      ) : inside ? (
        <>
          <Late name="SignInInside" props={{ lang, t: { telegramApp: t.telegramApp, telegram: t.auth.telegram, apiErrors: t.apiErrors }, known: inside, next, ...rules }}><p role="status" className="font-semibold">{t.telegramApp.opening}</p></Late>
          {/* A page that does not know its Telegram: the address still opens an account. */}
          {inside.standing === "none" ? byEmail : null}
          {/* Not beside "You are signed in". */}
          <div className="[[data-sign-in-inside=connect]~&]:hidden">{order}</div>
        </>
      ) : (
        <>
          {byEmail}
          {methods?.telegram ? (
            <>
              {methods.email ? <p className="text-center font-semibold text-slate">{e.or}</p> : <p className="text-slate">{t.auth.leadTelegram}</p>}
              <TelegramSignIn lang={lang} t={{ auth: t.auth, apiErrors: t.apiErrors, telegramCode: t.telegramCode }} next={next} label={e.continueTelegram} quiet={methods.email} {...rules} />
              {/* MarkX cannot tell that a Telegram account it has never seen
                  belongs to someone with an email account: a Telegram sign-in
                  then makes a new account. Said before it happens (D-119). */}
              {methods.email ? <p className="text-sm text-slate">{e.telegramEmailNote}</p> : null}
            </>
          ) : null}
          {google ? <GoogleButton lang={lang} t={{ apiErrors: t.apiErrors, google: googleWords(t) }} next={next} /> : null}
          {methods?.email ? (
            <p className="flex flex-wrap items-center gap-x-2">
              <span>{e.newHere}</span>
              <PageLink href={`/${lang}/register${keep}`} className="inline-flex min-h-12 items-center font-bold text-pine underline">{e.createAccount}</PageLink>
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
                rulesSeen={rules.rulesSeen}
                changedText={t.apiErrors.markx_rules_changed}
              />
              {rules.rules}
            </section>
          ) : null}
          {!methods?.email && !methods?.telegram && !methods?.sms ? <p role="alert" className="font-semibold">{t.auth.unavailable}</p> : null}
          {order}
        </>
      )}
      {selling && !me ? null : sell}
    </div>
  );
}
