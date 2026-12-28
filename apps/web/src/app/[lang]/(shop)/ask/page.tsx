import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { NeedsScript } from "@/components/NeedsScript";
import { ProductRequestForm } from "@/components/ProductRequestForm";
import { isLocale } from "@/lib/i18n";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { CARD } from "@/lib/ui";

export async function generateMetadata({ params }: PageProps<"/[lang]/ask">): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const t = await getMessages(lang);
  return publicPage({ lang, t, path: "/ask", title: t.ask.title, description: t.ask.lead });
}

// "Ask for a product" from the foot of every page (D-179): the same request that a search
// without a result offers (D-140), for whoever knows already what they want.
export default async function AskPage({ params }: PageProps<"/[lang]/ask">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  return (
    <div className="mx-auto max-w-lg space-y-4">
      <h1 className="text-2xl font-extrabold">{t.ask.title}</h1>
      <p className="text-slate">{t.ask.lead} {t.ask.signedIn}</p>
      <NeedsScript words={t.cart.needsScript} />
      <div className={`p-4 ${CARD}`}><ProductRequestForm query="" t={t.search} /></div>
    </div>
  );
}
