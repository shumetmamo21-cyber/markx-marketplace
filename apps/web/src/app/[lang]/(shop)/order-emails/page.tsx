import { notFound } from "next/navigation";

import { NeedsScript } from "@/components/NeedsScript";
import { OrderEmails } from "@/components/OrderEmails";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { titled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export async function generateMetadata({ params }: PageProps<"/[lang]/order-emails">) {
  return { ...(await titled(params, (t) => t.orderEmails.title)), robots: { index: false }, referrer: "no-referrer" as const };
}

// Where "No more emails" and "This is not mine" in an email about an order without an account lead
// (D-167).
export default async function OrderEmailsPage({ params }: PageProps<"/[lang]/order-emails">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{t.orderEmails.title}</h1>
      <NeedsScript words={t.cart.needsScript} />
      <section aria-label={t.orderEmails.title} className={`${CARD} p-5`}>
        <OrderEmails t={{ orderEmails: t.orderEmails, apiErrors: t.apiErrors }} />
      </section>
    </div>
  );
}
