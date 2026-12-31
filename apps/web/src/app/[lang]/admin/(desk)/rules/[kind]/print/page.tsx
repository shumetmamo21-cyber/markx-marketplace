import { BRAND } from "@/lib/brand";
import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { PrintButton } from "@/components/PrintButton";
import { RuleText } from "@/components/RuleText";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { ON_A4 } from "@/lib/on-paper";
import { isRuleKind } from "@/lib/rule-text";
import { staffTitled } from "@/lib/title";
import { LINK } from "@/lib/ui";

type Props = PageProps<"/[lang]/admin/rules/[kind]/print">;

export const generateMetadata = ({ params }: Props) => staffTitled(params, async (t) => {
  const { kind } = await params;
  return isRuleKind(kind) ? t.rules.names[kind] : undefined;
});

// A draft on A4 for the lawyer (D-153): both languages, each on a sheet of its own, the
// gaps marked, and on every one that it is a draft.
export default async function PrintRulePage({ params }: Props) {
  const { lang, kind } = await params;
  if (!isLocale(lang) || !isRuleKind(kind)) notFound();
  const [t, en, am, api] = await Promise.all([getMessages(lang), getMessages("en"), getMessages("am"), serverApi()]);
  const text = found(await api.GET("/api/v1/admin/rules/{kind}", { params: { path: { kind } } }));
  const r = t.rules;
  const both = [["am", am.rules, text.body_am], ["en", en.rules, text.body_en]] as const;
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <style>{ON_A4}</style>
      <div data-screen="" className="space-y-3">
        <PageLink href={`/${lang}/admin/rules/${kind}`} className={LINK}>{r.backToText}</PageLink>
        <h1 className="text-2xl font-extrabold">{r.names[kind]}</h1>
        <p className="text-slate">{r.printLead}</p>
        <PrintButton label={r.print} />
      </div>
      {both.map(([language, words, body], index) => (
        <article key={language} lang={language} data-new-sheet={index ? "" : undefined} className="space-y-3 border-t border-line pt-4">
          <p className="text-xl font-extrabold">{BRAND} · {words.names[kind]}</p>
          <p className="text-sm font-semibold">{fill(words.printDraftLine, { date: text.updated_at ? formatDateTime(text.updated_at, language) : "–" })}</p>
          <RuleText body={body} />
        </article>
      ))}
    </div>
  );
}
