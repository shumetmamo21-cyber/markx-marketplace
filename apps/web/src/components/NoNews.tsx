import { Note } from "@/components/Note";
import { PageLink } from "@/components/PageLink";
import { accountHref } from "@/lib/account-parts";
import type { components } from "@/lib/api/schema";
import type { Locale, Messages } from "@/lib/i18n";
import { BUTTON_QUIET, HEADING } from "@/lib/ui";

/** Whoever MarkX can reach neither in Telegram nor by email reads it where they wait for news
 * (D-166): a buyer on the page of an order, a shop on its first page. With the ways out of it
 * that this server and this account have. Nothing for anybody else, or while MarkX does not know. */
export function NoNews({ news, who, lang, t }: { news: components["schemas"]["NewsOut"] | undefined; who: "buyer" | "shop" | "applicant"; lang: Locale; t: Pick<Messages, "reach"> }) {
  if (news?.by !== "none") return null;
  const r = t.reach;
  const security = accountHref(lang, "security");
  return (
    <Note role="region" tone="ask" aria-labelledby="no-news" className="space-y-2">
      <h2 id="no-news" className={HEADING}>{r.title}</h2>
      <p>{r[who]}</p>
      {news.telegram_refuses ? <p>{r.refuses}</p> : null}
      {news.email_to_do || news.can_connect_telegram || news.bot_link ? (
        <>
          <p>{r.choose}</p>
          <div className="flex flex-wrap gap-2">
            {news.email_to_do ? <PageLink href={`${security}#sign-in-ways`} className={BUTTON_QUIET}>{news.email_to_do === "add" ? r.addEmail : r.confirmEmail}</PageLink> : null}
            {news.can_connect_telegram ? <PageLink href={`${security}#telegram`} className={BUTTON_QUIET}>{r.connect}</PageLink> : null}
            {news.bot_link ? <a href={news.bot_link} className={BUTTON_QUIET}>{r.openBot}</a> : null}
          </div>
        </>
      ) : null}
    </Note>
  );
}
