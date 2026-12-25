import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Note } from "@/components/Note";
import { PageLink } from "@/components/PageLink";
import { PrintButton } from "@/components/PrintButton";
import { RuleText } from "@/components/RuleText";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDate } from "@/lib/format";
import { fill, isLocale, type Locale } from "@/lib/i18n";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { ON_A4 } from "@/lib/on-paper";
import { coming, isRuleKind, type RuleKind } from "@/lib/rule-text";
import { ifAnswered } from "@/lib/title";
import { HEADING, LINK } from "@/lib/ui";

type Props = PageProps<"/[lang]/rules/[kind]">;

async function readText(lang: Locale, kind: RuleKind, version: string | string[] | undefined) {
  const wanted = typeof version === "string" && /^[1-9]\d{0,4}$/.test(version) ? Number(version) : undefined;
  if (version !== undefined && wanted === undefined) notFound();
  const api = await serverApi();
  return found(await api.GET("/api/v1/rules/{kind}", { params: { path: { kind }, query: { lang, version: wanted } } }));
}

export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
  const { lang, kind } = await params;
  if (!isLocale(lang) || !isRuleKind(kind)) return {};
  const { version } = await searchParams;
  // A text that is not published has no page, and so no title either.
  if (!(await ifAnswered(() => readText(lang, kind, version)))) return {};
  const t = await getMessages(lang);
  return publicPage({ lang, t, path: `/rules/${kind}`, title: t.rules.names[kind] });
}

// One of MarkX's rules (D-153), as the super administrator published it: its version, the
// day from which it holds, and every version before it. Until it is published there is no
// such page.
export default async function RulePage({ params, searchParams }: Props) {
  const { lang, kind } = await params;
  if (!isLocale(lang) || !isRuleKind(kind)) notFound();
  const { version } = await searchParams;
  const [t, text] = await Promise.all([getMessages(lang), readText(lang, kind, version)]);
  const r = t.rules;
  const here = `/${lang}/rules/${kind}`;
  const next = coming(text.versions);
  const day = (iso: string) => formatDate(iso, lang);
  return (
    <article className="mx-auto max-w-2xl space-y-4 pb-6">
      <style>{ON_A4}</style>
      <header className="space-y-1">
        <h1 className="text-2xl font-extrabold">{r.names[kind]}</h1>
        <p className="text-sm text-slate">{fill(text.state === "replaced" ? r.versionReplaced : r.versionFrom, { version: text.version, date: day(text.holds_from) })}</p>
      </header>
      {text.holds ? (
        next ? (
          <Note>
            <p>{fill(r.nextHolds, { date: day(next.holds_from) })}</p>
            <PageLink href={`${here}?version=${next.version}`} className={LINK}>{fill(r.readVersion, { version: next.version })}</PageLink>
          </Note>
        ) : null
      ) : (
        <Note tone="ask">
          <p className="font-semibold">{text.state === "coming" ? fill(r.notYet, { date: day(text.holds_from) }) : text.state === "held" ? r.older : r.replaced}</p>
          {text.versions.some((one) => one.holds) ? <PageLink href={here} className={LINK}>{r.readHolding}</PageLink>
            : text.state === "replaced" ? <PageLink href={here} className={LINK}>{r.readNext}</PageLink> : null}
        </Note>
      )}
      <RuleText body={text.body} />
      <div data-screen="" className="space-y-4 border-t border-line pt-4">
        <PrintButton label={r.print} />
        {text.versions.length > 1 ? (
          <section aria-labelledby="versions" className="space-y-1">
            <h2 id="versions" className={HEADING}>{r.versions}</h2>
            <ul>
              {text.versions.map((one) => (
                <li key={one.version}>
                  <PageLink href={`${here}?version=${one.version}`} aria-current={one.version === text.version ? "page" : undefined} className={LINK}>
                    {fill(one.state === "replaced" ? r.versionReplaced : r.versionFrom, { version: one.version, date: day(one.holds_from) })}
                  </PageLink>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
    </article>
  );
}
