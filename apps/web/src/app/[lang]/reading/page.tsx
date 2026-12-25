import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { LanguageSwitch } from "@/components/LanguageSwitch";
import { NeedsScript } from "@/components/NeedsScript";
import { OpeningScreen } from "@/components/OpeningScreen";
import { ReadAmharic } from "@/components/reading/ReadAmharic";
import { Wordmark } from "@/components/Wordmark";
import { isLocale } from "@/lib/i18n";
import { ONLY_MARKX } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { chapterIn, readingWords } from "@/lib/reading";

export const metadata: Metadata = { ...ONLY_MARKX, robots: { index: false, follow: false } };

// For somebody without an account who reads all the Amharic (D-157), with the link that the
// super administrator sent them. A frame of its own: nothing else of MarkX opens from here.
// The page asks for the texts itself; the link's cookie never comes to this server.
export default async function ReadingPage({ params, searchParams }: PageProps<"/[lang]/reading">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const chapter = chapterIn((await searchParams).chapter);
  const t = await getMessages(lang);
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-line">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between px-4 py-2">
          <Wordmark label={t.brand.tagline} />
          <Suspense fallback={null}><LanguageSwitch lang={lang} label={t.nav.language} title={t.nav.languageLabel} /></Suspense>
        </div>
      </header>
      <main id="main" className="mx-auto w-full max-w-6xl flex-1 space-y-4 px-4 py-6">
        <h1 className="text-2xl font-extrabold">{t.reading.title}</h1>
        <NeedsScript words={t.cart.needsScript} />
        <ReadAmharic lang={lang} t={readingWords(t)} staff={false} home={`/${lang}/reading`} chapter={chapter} waits={t.email.askingLink} />
      </main>
      <OpeningScreen label={t.nav.opening} />
    </div>
  );
}
