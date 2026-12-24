import { notFound } from "next/navigation";

import { MyNewAuthenticator, StaffPasswordForm } from "@/components/admin/StaffKeys";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { staffKeyErrors } from "@/lib/staff-key-words";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/my-sign-in">) => staffTitled(params, (t) => t.staffKeys.title);

// Every member of staff changes their own password and authenticator here (D-151). Both ask
// for what they have now, as the staff sign-in does; the API checks it again.
export default async function MySignInPage({ params }: PageProps<"/[lang]/admin/my-sign-in">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const k = t.staffKeys;
  const words = { staffKeys: k, apiErrors: staffKeyErrors(t) };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{k.title}</h1>
      <p className="max-w-3xl text-slate">{k.lead}</p>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section aria-labelledby="my-password" className={`${CARD} space-y-4 p-4`}>
          <h2 id="my-password" className={HEADING}>{k.passwordTitle}</h2>
          <StaffPasswordForm t={words} />
        </section>
        <section aria-labelledby="my-authenticator" className={`${CARD} space-y-4 p-4`}>
          <h2 id="my-authenticator" className={HEADING}>{k.authTitle}</h2>
          <p>{k.authLead}</p>
          <MyNewAuthenticator lang={lang} t={words} />
        </section>
      </div>
    </div>
  );
}
