import { notFound } from "next/navigation";

import { RuleEditor } from "@/components/admin/RuleEditor";
import { PageLink } from "@/components/PageLink";
import { RuleText } from "@/components/RuleText";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { addisDay, formatDate, formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { isRuleKind } from "@/lib/rule-text";
import { editorWords } from "@/lib/rule-words";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

type Props = PageProps<"/[lang]/admin/rules/[kind]">;

export const generateMetadata = ({ params }: Props) => staffTitled(params, async (t) => {
  const { kind } = await params;
  return isRuleKind(kind) ? t.rules.names[kind] : undefined;
});

// One of the four texts (D-153): the super administrator writes it, sees it as everybody
// will, saves it and publishes it. Other staff read it.
export default async function StaffRulePage({ params }: Props) {
  const { lang, kind } = await params;
  if (!isLocale(lang) || !isRuleKind(kind)) notFound();
  const [t, am, en, me, api] = await Promise.all([getMessages(lang), getMessages("am"), getMessages("en"), getMe(), serverApi()]);
  const text = found(await api.GET("/api/v1/admin/rules/{kind}", { params: { path: { kind } } }));
  const r = t.rules;
  const writes = me?.staff?.capabilities.includes("manage_staff_and_settings") ?? false;
  return (
    <div className="space-y-4">
      <PageLink href={`/${lang}/admin/rules`} className={LINK}>{r.back}</PageLink>
      <h1 className="text-2xl font-extrabold">{r.names[kind]}</h1>
      <p className="max-w-3xl text-sm text-slate">
        {text.updated_at ? fill(r.savedBy, { who: text.updated_by ?? "–", date: formatDateTime(text.updated_at, lang) }) : r.firstDraft}{" "}
        <PageLink href={`/${lang}/admin/rules/${kind}/print`} className="font-semibold text-pine underline">{r.printDraft}</PageLink>
      </p>
      {writes ? (
        <RuleEditor
          kind={kind}
          lang={lang}
          text={{ en: text.body_en, am: text.body_am, revision: text.revision }}
          today={addisDay()}
          furthest={addisDay(new Date(new Date().getTime() + 366 * 86_400_000))}
          newest={text.versions[0]?.version ?? 0}
          t={editorWords(t, kind, { am, en })}
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <p className="lg:col-span-2">{r.onlySuper}</p>
          <div lang="am" className={`${CARD} p-4`}><RuleText body={text.body_am} /></div>
          <div lang="en" className={`${CARD} p-4`}><RuleText body={text.body_en} /></div>
        </div>
      )}
      <section aria-labelledby="versions" className="space-y-1">
        <h2 id="versions" className={HEADING}>{r.versions}</h2>
        {text.versions.length ? (
          <ul>
            {text.versions.map((one) => (
              <li key={one.version}>
                <PageLink href={`/${lang}/rules/${kind}?version=${one.version}`} className={LINK}>
                  {fill(one.state === "replaced" ? r.versionReplaced : r.versionFrom, { version: one.version, date: formatDate(one.holds_from, lang) })}{one.holds ? ` · ${r.holdsNow}` : ""}
                </PageLink>
              </li>
            ))}
          </ul>
        ) : <p className="text-slate">{r.stateNone}</p>}
      </section>
    </div>
  );
}
