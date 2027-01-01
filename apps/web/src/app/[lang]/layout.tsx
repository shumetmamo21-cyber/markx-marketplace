import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import { notFound } from "next/navigation";

import "../globals.css";
import { EarlyPress } from "@/components/EarlyPress";
import { ResilienceProvider } from "@/components/Resilience";
import { EARLY_PRESS, EARLY_SAID } from "@/lib/early-press";
import { isSecure } from "@/lib/cookies";
import { resilienceText } from "@/lib/fallback-text";
import { FORGET_START_UP, ledByAnotherSite } from "@/lib/foreign";
import { LOCALES, isLocale } from "@/lib/i18n";
import { publicPage, siteAddress } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { MINE_KEY } from "@/lib/phone/names";
import { startPhone } from "@/lib/phone/start";
import { hasEnded, isInside } from "@/lib/session";
import { whichShell } from "@/lib/shell";
import { COLOURS } from "@/lib/theme";

export const dynamicParams = false;

export function generateStaticParams() {
  return LOCALES.map((lang) => ({ lang }));
}

export async function generateMetadata({ params }: LayoutProps<"/[lang]">): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const t = await getMessages(lang);
  return {
    metadataBase: siteAddress(),
    // Every page that says nothing of itself has the site's own card (D-141).
    ...publicPage({ lang, t, path: "" }),
    title: { default: t.meta.title, template: `%s · ${t.brand.wordmark}` },
    description: t.meta.description,
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: COLOURS.highland, // the founder's green (D-113)
};

export default async function RootLayout({ children, params }: LayoutProps<"/[lang]">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const ended = await hasEnded();
  // What only a page inside Telegram needs is fetched there alone (D-202).
  const passedOn = ledByAnotherSite((await headers()).get("sec-fetch-site"));
  const inside = (await isInside()) ? await (await import("@/components/telegram/InsideHere")).insideHere(lang, t) : null;
  return (
    <html lang={lang}>
      <body className="min-h-dvh bg-white text-ink antialiased">
        {passedOn ? <script dangerouslySetInnerHTML={{ __html: FORGET_START_UP }} /> : null}
        {/* What is pressed before the page can answer is not lost (D-136). */}
        <script dangerouslySetInnerHTML={{ __html: EARLY_PRESS }} />
        {/* Whether this tab is the app (D-204). */}
        <script dangerouslySetInnerHTML={{ __html: whichShell(isSecure()) }} />
        {/* What a phone does for the site by itself (D-203). */}
        <script dangerouslySetInnerHTML={{ __html: startPhone(MINE_KEY, ended) }} />
        <p id={EARLY_SAID} aria-live="polite" className="sr-only" data-words={t.nav.waits} suppressHydrationWarning dangerouslySetInnerHTML={{ __html: "" }} />
        {/* The words for a failed call and the error pages (D-100). */}
        <ResilienceProvider text={resilienceText(lang, t)}>{children}</ResilienceProvider>
        <EarlyPress />
        {inside}
      </body>
    </html>
  );
}
