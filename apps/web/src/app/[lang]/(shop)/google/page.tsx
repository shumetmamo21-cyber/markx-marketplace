import { notFound, redirect } from "next/navigation";

import { GoogleBack } from "@/components/google/GoogleBack";
import { GoogleGo } from "@/components/google/GoogleGo";
import { GoogleSettings } from "@/components/google/GoogleSettings";
import { NeedsScript } from "@/components/NeedsScript";
import { Note } from "@/components/Note";
import { Notices } from "@/components/Notices";
import { PageLink } from "@/components/PageLink";
import { rulesShown } from "@/components/RulesSentence";
import { accountHref } from "@/lib/account-parts";
import { askWords } from "@/lib/ask-again";
import { signInWords } from "@/lib/email-sign-in";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { safeNext } from "@/lib/safe-next";
import { getSignedIn, getSignInMethods, googleOpens } from "@/lib/session";
import { titled } from "@/lib/title";
import { CARD, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/google">) => titled(params, (t) => t.google.title);

// Where Google sends the browser back to (D-205), without a language: the proxy adds the one of this
// browser. Signed in, and opened without Google's words behind it: what the account has of Google.
export default async function GooglePage({ params, searchParams }: PageProps<"/[lang]/google">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const g = t.google;
  const said = await searchParams;
  const back = said.state !== undefined;
  const me = await getSignedIn();
  const [methods, opens] = await Promise.all([getSignInMethods(), googleOpens()]);
  const security = accountHref(lang, "security");
  const next = safeNext(said.next, `/${lang}/orders`);
  if (said.go !== undefined && me) redirect(next);
  if (back || !me) {
    if (!methods.google) redirect(`/${lang}/sign-in`);
    return (
      <div className="mx-auto max-w-md space-y-5">
        <NeedsScript words={t.cart.needsScript} />
        {said.go !== undefined && !back ? <GoogleGo lang={lang} g={g} t={{ apiErrors: t.apiErrors }} next={next} /> : <GoogleBack lang={lang} g={g} signedIn={Boolean(me)} t={{ apiErrors: t.apiErrors, email: signInWords(t.email) }} telegram={methods.telegram} security={security} {...(await rulesShown(lang, t))} />}
      </div>
    );
  }
  const again = askWords(t, "close");
  const proof = { ...again, lead: g.proof, signInLead: `${g.proof} ${t.askAgain.signInLead}` };
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{g.title}</h1>
      <Notices>
        <section className={`${CARD} space-y-4 p-5`}>
          <p className="font-semibold wrap-anywhere">{me.google ? fill(g.isConnected, { email: me.google }) : g.isNot}</p>
          <p className="text-slate">{g.settingsLead}</p>
          {me.only_google ? (
            <Note data-only-google="">{g.onlyWay} <PageLink href={`/${lang}/forgot-password`} className={LINK}>{g.forgot}</PageLink></Note>
          ) : !me.google && !methods.google ? null : !me.google && !opens ? <Note>{g.elsewhere}</Note> : (
            <GoogleSettings key={me.google ?? ""} lang={lang} email={me.google ?? null} g={g} t={{ apiErrors: t.apiErrors }} proof={proof} signIn={`/${lang}/sign-in?next=${encodeURIComponent(`/${lang}/google`)}`} />
          )}
        </section>
      </Notices>
      <p><PageLink href={security} className={LINK}>{g.toAccount}</PageLink></p>
    </div>
  );
}
