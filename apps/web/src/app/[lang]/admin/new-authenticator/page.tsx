import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AFTER, anotherWords } from "@/components/admin/AnotherAccount";
import { LostAuthenticator } from "@/components/admin/LostAuthenticator";
import { TelegramSignIn } from "@/components/TelegramSignIn";
import { Wordmark } from "@/components/Wordmark";
import { shownAs } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { ONLY_MARKX } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { getMe, getSignInMethods } from "@/lib/session";
import { staffKeyErrors } from "@/lib/staff-key-words";

export const metadata: Metadata = { ...ONLY_MARKX, robots: { index: false, follow: false } };

// For somebody of the staff who lost the authenticator (D-151): outside the staff area,
// which they cannot enter without one. The link stands after the "#", which never reaches a
// server with the page. Whoever has to sign in, or to change to another account, does it on
// this very page, with Telegram and nothing else (D-160): an email address and a password
// cannot open the link, and the link stays in the tab.
export default async function NewAuthenticatorPage({ params, searchParams }: PageProps<"/[lang]/admin/new-authenticator">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const me = await getMe();
  const methods = me ? null : await getSignInMethods();
  const changed = AFTER === `way=${(await searchParams).way}`;
  return (
    <main id="main" className="mx-auto max-w-md space-y-5 px-4 py-12">
      <Wordmark label={t.brand.tagline} />
      <h1 className="text-2xl font-extrabold">{t.staffKeys.pageTitle}</h1>
      {me ? <p className="break-words text-sm text-slate">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p> : null}
      <LostAuthenticator
        // Another account, another beginning; the link itself stays in the tab.
        key={me?.id ?? "nobody"}
        lang={lang}
        who={me ? shownAs(me) : null}
        telegram={methods?.telegram ? <TelegramSignIn lang={lang} t={{ auth: t.auth, apiErrors: t.apiErrors, telegramCode: t.telegramCode }} next={`/${lang}/admin/new-authenticator`} unknown={t.staffKeys.unknownTelegram} focused={changed} /> : null}
        t={{ staffKeys: t.staffKeys, apiErrors: staffKeyErrors(t), another: anotherWords(t.staffKeys), signIn: t.auth.title, staffNeedTelegram: t.email.staffNeedTelegram, oneMoment: t.email.askingLink }}
      />
    </main>
  );
}
