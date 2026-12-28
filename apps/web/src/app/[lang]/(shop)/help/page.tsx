import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { serverApi } from "@/lib/api/server";
import { helpAnswers, helpGroups } from "@/lib/guide";
import { isLocale } from "@/lib/i18n";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { publishedRules } from "@/lib/published-rules";
import { isRuleKind } from "@/lib/rule-text";
import { CARD, HEADING, LINK } from "@/lib/ui";

export async function generateMetadata({ params }: PageProps<"/[lang]/help">): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const t = await getMessages(lang);
  return publicPage({ lang, t, path: "/help", title: t.help.title });
}

// Help, from the side menu (D-118, D-142): short answers, and how to reach MarkX.
// The contact is the setting `support.contact`, PROVISIONAL (P-118-1) and
// empty until the founder fills it in; the page then says so.
export default async function HelpPage({ params }: PageProps<"/[lang]/help">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const [{ data }, rules] = await Promise.all([api.GET("/api/v1/help", {}), publishedRules()]);
  const h = t.help;
  const groups = helpGroups(t, helpAnswers(t, lang, data));
  return (
    <div className="mx-auto max-w-2xl space-y-4 pb-6">
      <h1 className="text-2xl font-extrabold">{h.title}</h1>
      <p className="text-slate">{h.lead}</p>
      <nav aria-labelledby="questions" className={`${CARD} px-4 py-3`}>
        <h2 id="questions" className={HEADING}>{h.contents}</h2>
        <ul>
          {groups.map((group) => <li key={group.id}><a href={`#${group.id}`} className={LINK}>{group.title}</a></li>)}
          <li><a href="#help-contact" className={LINK}>{h.contactTitle}</a></li>
        </ul>
      </nav>
      {groups.map((group) => (
        <section key={group.id} id={group.id} aria-labelledby={`${group.id}-title`} className="scroll-mt-28 space-y-3 pt-2">
          <h2 id={`${group.id}-title`} className="text-xl font-extrabold">{group.title}</h2>
          <ul className="space-y-3">
            {group.answers.map((answer) => (
              <li key={answer.id} id={`help-${answer.id}`} className={`${CARD} scroll-mt-28 p-4`}>
                <h3 className="font-bold">{answer.title}</h3>
                {answer.lines.map((line) => <p key={line} className="text-slate">{line}</p>)}
                {answer.id === "lost-order" ? <p><PageLink href={`/${lang}/lost-order`} className={LINK}>{t.lostOrder.title}</PageLink></p> : null}
                {answer.id === "sell" ? (
                  <div className="mt-2 flex flex-wrap gap-x-6">
                    <PageLink href={`/${lang}/selling`} className={LINK}>{t.guide.title}</PageLink>
                    <PageLink href={`/${lang}/seller`} className={LINK}>{t.menu.becomeSeller}</PageLink>
                    {/* What may never be sold (D-114): here, in the guide, and where a shop puts up a product. */}
                    <PageLink href={`/${lang}/banned-items`} className={LINK}>{t.banned.title}</PageLink>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ))}
      {rules.length ? (
        <section aria-labelledby="help-rules" className={`${CARD} space-y-1 p-4`}>
          <h2 id="help-rules" className={HEADING}>{t.rules.helpTitle}</h2>
          <p className="text-slate">{t.rules.helpLead}</p>
          <ul>
            {rules.map(({ kind }) => (isRuleKind(kind) ? <li key={kind}><PageLink href={`/${lang}/rules/${kind}`} className={LINK}>{t.rules.names[kind]}</PageLink></li> : null))}
          </ul>
        </section>
      ) : null}
      <section aria-labelledby="help-contact" className="space-y-1 rounded-card border border-line bg-mint p-4">
        <h2 id="help-contact" className={`${HEADING} scroll-mt-28`}>{h.contactTitle}</h2>
        {data?.support_contact ? (
          <p>
            {h.contactLead} <strong className="break-words">{data.support_contact}</strong>
          </p>
        ) : (
          <p className="text-slate">{h.contactNone}</p>
        )}
      </section>
    </div>
  );
}
