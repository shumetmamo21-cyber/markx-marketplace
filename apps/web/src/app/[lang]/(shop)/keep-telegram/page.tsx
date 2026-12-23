import { notFound } from "next/navigation";

import { KeepTelegram } from "@/components/KeepTelegram";
import { NeedsScript } from "@/components/NeedsScript";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { titled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export async function generateMetadata({ params }: PageProps<"/[lang]/keep-telegram">) {
  return { ...(await titled(params, (t) => t.telegramOff.keepTitle)), robots: { index: false } };
}

// Where the link in MarkX's email about a Telegram account that is being taken
// off leads (D-135). The link stands after the "#", which never reaches a server
// with the page, and only the button uses it.
export default async function KeepTelegramPage({ params }: PageProps<"/[lang]/keep-telegram">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{t.telegramOff.keepTitle}</h1>
      <NeedsScript words={t.cart.needsScript} />
      <section aria-label={t.telegramOff.keepTitle} className={`${CARD} p-5`}>
        <KeepTelegram lang={lang} t={{ telegramOff: t.telegramOff, apiErrors: t.apiErrors }} />
      </section>
    </div>
  );
}
