import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { LanguageSwitch } from "@/components/LanguageSwitch";
import { NeedsScript } from "@/components/NeedsScript";
import { RiderPage } from "@/components/rider/RiderPage";
import { Wordmark } from "@/components/Wordmark";
import { supportContact } from "@/lib/api/support";
import { isLocale } from "@/lib/i18n";
import { ONLY_MARKX } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { riderWords } from "@/lib/rider-words";

// Made when it is asked for, as every page: made beforehand, the language button would come only
// with the scripts.
export const dynamic = "force-dynamic";

export const metadata: Metadata = { ...ONLY_MARKX, robots: { index: false, follow: false } };

// For the rider of one delivery, without an account (S-15, D-161). A frame of its own: nothing
// else of MarkX opens from here. The link stands after the "#", which never reaches this server;
// the page asks the API for the delivery itself.
export default async function RiderLinkPage({ params }: PageProps<"/[lang]/rider">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  return (
    <div className="flex min-h-dvh flex-col bg-white">
      <header className="border-b-2 border-slate">
        <div className="mx-auto flex max-w-xl flex-wrap items-center justify-between px-3 py-1">
          <Wordmark label={t.brand.tagline} />
          <Suspense fallback={null}><LanguageSwitch lang={lang} label={t.nav.language} title={t.nav.languageLabel} /></Suspense>
        </div>
      </header>
      <main id="main" className="mx-auto w-full max-w-xl flex-1 space-y-4 px-3 py-4">
        <h1 className="text-2xl font-extrabold">{t.rider.title}</h1>
        <NeedsScript words={t.cart.needsScript} />
        <RiderPage lang={lang} contact={await supportContact()} t={riderWords(t)} payment={{ telebirr: t.checkout.pay_telebirr, bank_transfer: t.checkout.pay_bank_transfer, ethqr: t.checkout.pay_ethqr }} />
      </main>
    </div>
  );
}
