import { notFound } from "next/navigation";

import { ResetPasswordForm } from "@/components/EmailLinks";
import { resetWords } from "@/lib/email-sign-in";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getSignInMethods } from "@/lib/session";
import { titled } from "@/lib/title";

export async function generateMetadata({ params }: PageProps<"/[lang]/reset-password">) {
  return { ...(await titled(params, (t) => t.email.resetTitle)), robots: { index: false } };
}

// Where the link in MarkX's "Forgot password?" email leads (D-122). The link
// itself stands after the "#", which never reaches a server with the page:
// the form reads it in the browser. A link that went out still works when
// email was switched off since, so this page does not ask whether it is on.
export default async function ResetPasswordPage({ params }: PageProps<"/[lang]/reset-password">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const methods = await getSignInMethods();
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{t.email.resetTitle}</h1>
      <section aria-label={t.email.resetTitle} className="rounded-card border border-line bg-white p-5">
        <ResetPasswordForm lang={lang} t={{ email: resetWords(t.email), apiErrors: t.apiErrors }} minLength={methods.password_min_length} />
      </section>
    </div>
  );
}
