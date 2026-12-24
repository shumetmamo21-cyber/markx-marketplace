import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { LostAuthenticator } from "@/components/admin/LostAuthenticator";
import { Wordmark } from "@/components/Wordmark";
import { shownAs } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { ONLY_MARKX } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { staffKeyErrors } from "@/lib/staff-key-words";

export const metadata: Metadata = { ...ONLY_MARKX, robots: { index: false, follow: false } };

// For somebody of the staff who lost the authenticator (D-151): outside the staff area,
// which they cannot enter without one. The link stands after the "#", which never reaches a
// server with the page.
export default async function NewAuthenticatorPage({ params }: PageProps<"/[lang]/admin/new-authenticator">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const me = await getMe();
  return (
    <main id="main" className="mx-auto max-w-md space-y-5 px-4 py-12">
      <Wordmark label={t.brand.tagline} />
      <h1 className="text-2xl font-extrabold">{t.staffKeys.pageTitle}</h1>
      {me ? <p className="break-words text-sm text-slate">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p> : null}
      <LostAuthenticator
        lang={lang}
        signedIn={me !== null}
        t={{ staffKeys: t.staffKeys, apiErrors: staffKeyErrors(t), signIn: t.auth.title, signOut: t.auth.signOut, staffNeedTelegram: t.email.staffNeedTelegram, oneMoment: t.email.askingLink }}
      />
    </main>
  );
}
