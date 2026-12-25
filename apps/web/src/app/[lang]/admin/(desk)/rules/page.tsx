import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { serverApi } from "@/lib/api/server";
import { formatDate, formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { coming, isRuleKind } from "@/lib/rule-text";
import { staffTitled } from "@/lib/title";
import { BUTTON_QUIET, CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/rules">) => staffTitled(params, (t) => t.rules.adminTitle);

// The four texts of MarkX's rules (D-153): how each stands. Every member of staff reads
// them; the super administrator writes and publishes.
export default async function StaffRulesPage({ params }: PageProps<"/[lang]/admin/rules">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const r = t.rules;
  const { data } = await (await serverApi()).GET("/api/v1/admin/rules", {});
  if (!data) return <p role="alert" className="font-semibold text-clay">{t.apiErrors.unknown}</p>;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{r.adminTitle}</h1>
      <p className="max-w-3xl text-slate">{r.adminLead}</p>
      <ul className="grid gap-4 md:grid-cols-2">
        {data.map((text) => {
          if (!isRuleKind(text.kind)) return null;
          const holding = text.versions.find((one) => one.holds);
          const next = coming(text.versions);
          const gaps = Math.max(text.gaps_en, text.gaps_am);
          return (
            <li key={text.kind} className={`${CARD} flex flex-col gap-2 p-4`}>
              <h2 className={HEADING}>{r.names[text.kind]}</h2>
              <p className="font-semibold">
                {holding ? fill(r.stateHolds, { version: holding.version, date: formatDate(holding.holds_from, lang) }) : next ? null : r.stateNone}
                {next ? <span className="block">{fill(r.stateNext, { version: next.version, date: formatDate(next.holds_from, lang) })}</span> : null}
              </p>
              <p className="text-sm text-slate">
                {text.updated_at ? fill(r.savedBy, { who: text.updated_by ?? "–", date: formatDateTime(text.updated_at, lang) }) : r.firstDraft}
                {gaps ? ` ${fill(r.gapsLeft, { count: gaps })}` : ""}
              </p>
              <div className="mt-auto flex flex-wrap items-center gap-x-4 gap-y-2 pt-2">
                <PageLink href={`/${lang}/admin/rules/${text.kind}`} className={BUTTON_QUIET}>{r.open}</PageLink>
                <PageLink href={`/${lang}/admin/rules/${text.kind}/print`} className={LINK}>{r.printDraft}</PageLink>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
