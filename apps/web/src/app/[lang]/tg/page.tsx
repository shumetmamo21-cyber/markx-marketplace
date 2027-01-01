import type { Metadata } from "next";
import { headers } from "next/headers";
import { notFound } from "next/navigation";

import { NeedsScript } from "@/components/NeedsScript";
import { Entry } from "@/components/telegram/Entry";
import { Wordmark } from "@/components/Wordmark";
import { isLocale } from "@/lib/i18n";
import { ONLY_MARKX } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";

export const metadata: Metadata = { ...ONLY_MARKX, robots: { index: false, follow: false } };

// Where MarkX begins inside Telegram (D-202): the address that the founder gives to @BotFather, and
// that every button of the bot leads to. It is on the screen for a moment, and it is the one page
// that may stand in a frame of Telegram's own site (`next.config.ts`): it shows nothing about anybody.
export default async function TelegramEntryPage({ params }: PageProps<"/[lang]/tg">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const errors = Object.fromEntries((["telegram_data_expired", "telegram_data_used", "telegram_linking_unavailable", "telegram_not_configured", "rate_limited", "unknown"] as const).flatMap((code) => (code in t.apiErrors ? [[code, t.apiErrors[code as "unknown"]]] : []))) as { unknown: string };
  return (
    <main id="main" className="mx-auto max-w-md space-y-5 px-4 py-12">
      <Wordmark label={t.brand.tagline} />
      <NeedsScript words={t.cart.needsScript} />
      {/* An iPhone older than iOS 16.4 does not say which site led here (D-211): then a person says it. */}
      <Entry ask={(await headers()).get("sec-fetch-site") === null} t={{ telegramApp: t.telegramApp, apiErrors: errors }} />
    </main>
  );
}
