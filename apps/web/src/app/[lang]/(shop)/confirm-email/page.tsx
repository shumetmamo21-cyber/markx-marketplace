import { notFound } from "next/navigation";

import { ConfirmEmail } from "@/components/EmailLinks";
import { confirmWords, shownAs } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { titled } from "@/lib/title";

export async function generateMetadata({ params }: PageProps<"/[lang]/confirm-email">) {
  return { ...(await titled(params, (t) => t.email.confirmTitle)), robots: { index: false } };
}

// Where the link in MarkX's "Confirm your email address" email leads (D-122).
// It confirms the address only for someone signed in to the account that has
// it (P-122-7), and only once they press the button: mail programs open links
// on their own to check them. The link stands after the "#", which never
// reaches a server with the page.
export default async function ConfirmEmailPage({ params }: PageProps<"/[lang]/confirm-email">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const me = await getMe();
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{t.email.confirmTitle}</h1>
      <section aria-label={t.email.confirmTitle} className="space-y-4 rounded-card border border-line bg-white p-5">
        {me ? <p className="break-words text-sm text-slate">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p> : null}
        <ConfirmEmail
          lang={lang}
          t={{ email: confirmWords(t.email), apiErrors: t.apiErrors }}
          // A corrected address that waits is the only one a link still works for (D-128).
          account={me ? { address: me.new_email ?? me.email ?? null, confirmed: me.email_confirmed ?? false, recovers: me.email_recovery ?? false } : null}
          signOut={t.auth.signOut}
        />
      </section>
    </div>
  );
}
