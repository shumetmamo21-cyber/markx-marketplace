import { notFound } from "next/navigation";

import { LostOrderForm } from "@/components/LostOrder";
import { NeedsScript } from "@/components/NeedsScript";
import { PageLink } from "@/components/PageLink";
import { tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { turnstileSiteKey } from "@/lib/bot-check";
import { SHORTS } from "@/lib/brand";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { titled } from "@/lib/title";
import { BUTTON, CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/lost-order">) => titled(params, (t) => t.lostOrder.title);

// "Find my order", also "I lost my order" (D-167, D-179): with an account under "Your orders";
// without one the bot shows the orders kept in that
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
      <section aria-labelledby="with-account" className={`${CARD} space-y-3 p-5`}>
        <h2 id="with-account" className={HEADING}>{l.withAccount}</h2>
        <p>{l.account}</p>
        <PageLink href={`/${lang}/orders`} className={BUTTON}>{l.toOrders}</PageLink>
      </section>
      <div>
        <h2 className={HEADING}>{l.withoutAccount}</h2>
        <p className="text-slate">{l.lead}</p>
      </div>
      {data?.telegram_link ? (
        <section aria-labelledby="lost-telegram" className={`${CARD} space-y-3 p-5`}>
          <h3 id="lost-telegram" className={HEADING}>{l.telegramTitle}</h3>
          <p>{l.telegramText}</p>
          <a href={data.telegram_link} target="_blank" rel="noopener noreferrer" className={BUTTON}>{l.telegramOpen}</a>
        </section>
      ) : null}
      {data?.email ? (
        <section aria-labelledby="lost-email" className={`${CARD} space-y-3 p-5`}>
          <h3 id="lost-email" className={HEADING}>{l.emailTitle}</h3>
          <p>{l.emailText}</p>
          <LostOrderForm lang={lang} t={{ keep: t.keep, lostOrder: l, apiErrors: t.apiErrors }} siteKey={turnstileSiteKey()} />
        </section>
      ) : null}
      <section aria-labelledby="lost-nowhere" className={`${CARD} space-y-2 p-5`}>
        <h3 id="lost-nowhere" className={HEADING}>{l.nowhereTitle}</h3>
        <p>{fill(l.nowhereText, { letters: SHORTS.map((short) => fill(l.letters, { short })).join(l.or) })}</p>
        <PageLink href={`/${lang}/help#help-contact`} className={LINK}>{t.help.contactTitle}</PageLink>
      </section>
    </div>
  );
}
