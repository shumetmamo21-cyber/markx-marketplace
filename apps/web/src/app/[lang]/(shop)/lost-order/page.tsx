import { notFound } from "next/navigation";

import { LostOrderForm } from "@/components/LostOrder";
import { NeedsScript } from "@/components/NeedsScript";
import { PageLink } from "@/components/PageLink";
import { tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { turnstileSiteKey } from "@/lib/bot-check";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { titled } from "@/lib/title";
import { BUTTON, CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/lost-order">) => titled(params, (t) => t.lostOrder.title);

// "I lost my order" (D-167), for a buyer without an account: the bot shows the orders kept in that
// Telegram, and an address gets the links of its open orders once more. Only the ways this server
// has are here.
export default async function LostOrderPage({ params }: PageProps<"/[lang]/lost-order">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const { data } = await tried((await serverApi()).GET("/api/v1/guest-orders/lost", {}));
  const l = t.lostOrder;
  return (
    <div className="mx-auto max-w-md space-y-5">
      <h1 className="text-2xl font-extrabold">{l.title}</h1>
      <NeedsScript words={t.cart.needsScript} />
      <p className="text-slate">{l.lead}</p>
      {data?.telegram_link ? (
        <section aria-labelledby="lost-telegram" className={`${CARD} space-y-3 p-5`}>
          <h2 id="lost-telegram" className={HEADING}>{l.telegramTitle}</h2>
          <p>{l.telegramText}</p>
          <a href={data.telegram_link} target="_blank" rel="noopener noreferrer" className={BUTTON}>{l.telegramOpen}</a>
        </section>
      ) : null}
      {data?.email ? (
        <section aria-labelledby="lost-email" className={`${CARD} space-y-3 p-5`}>
          <h2 id="lost-email" className={HEADING}>{l.emailTitle}</h2>
          <p>{l.emailText}</p>
          <LostOrderForm lang={lang} t={{ keep: t.keep, lostOrder: l, apiErrors: t.apiErrors }} siteKey={turnstileSiteKey()} />
        </section>
      ) : null}
      <section aria-labelledby="lost-nowhere" className={`${CARD} space-y-2 p-5`}>
        <h2 id="lost-nowhere" className={HEADING}>{l.nowhereTitle}</h2>
        <p>{l.nowhereText}</p>
        <PageLink href={`/${lang}/help#help-contact`} className={LINK}>{t.help.contactTitle}</PageLink>
      </section>
      <p><PageLink href={`/${lang}/sign-in`} className={LINK}>{l.account}</PageLink></p>
    </div>
  );
}
