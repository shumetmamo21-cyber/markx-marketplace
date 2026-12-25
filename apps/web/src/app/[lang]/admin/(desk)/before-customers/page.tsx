import { notFound } from "next/navigation";

import { LaunchSay, type SayWords } from "@/components/admin/LaunchSay";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { CHECK, CLOSE, HELP } from "@/lib/icons";
import { factWords, nextStep, sayWords } from "@/lib/launch";
import { getMessages } from "@/lib/messages";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/before-customers">) => staffTitled(params, (t) => t.launch.title);

const LOOK = {
  done: { icon: CHECK, colour: "border-highland bg-mint text-pine" },
  not_done: { icon: CLOSE, colour: "border-clay bg-white text-clay" },
  not_known: { icon: HELP, colour: "border-slate bg-white text-slate" },
} as const;

// The twelve marks before real customers (the blueprint, Part One, 7.1; D-162), for the super
// administrator. What MarkX reads itself stands there as it is at this moment, and has no
// button; what only the founder can know has one, and the founder's note stands beside it.
export default async function BeforeCustomersPage({ params }: PageProps<"/[lang]/admin/before-customers">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, answer] = await Promise.all([getMessages(lang), serverApi().then((api) => api.GET("/api/v1/admin/before-customers", {}))]);
  const page = allowed(answer);
  if (!page) return <p role="alert">{t.admin.notAllowed}</p>;
  const w = t.launch;
  const words: SayWords = sayWords(t);
  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <h1 className="text-2xl font-extrabold">{w.title}</h1>
        <p className="text-lg font-bold" data-done={page.done}>{fill(w.count, { done: page.done, of: page.marks.length })}</p>
        <p className="text-slate">{w.lead}</p>
      </header>
      <ol className="grid items-start gap-3 lg:grid-cols-2">
        {page.marks.map((mark) => {
          const look = LOOK[mark.state];
          const next = mark.next ? nextStep(t, lang, mark) : null;
          return (
            <li key={mark.number} data-mark={mark.number} data-state={mark.state} className="min-w-0">
              {/* A section: after an answer the keyboard comes back to its heading (`useActing`). */}
              <section aria-labelledby={`mark-${mark.number}`} className={`${CARD} space-y-3 p-4`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 id={`mark-${mark.number}`} className={`${HEADING} min-w-0 wrap-anywhere`}>{mark.number}. {w[`mark_${mark.number}` as "mark_1"]}</h2>
                <span className={`inline-flex items-center gap-1 rounded-full border px-3 py-1 text-sm font-bold ${look.colour}`}><Icon d={look.icon} className="h-4 w-4" />{w[mark.state]}</span>
              </div>
              {mark.facts.length ? (
                <ul className="space-y-1">
                  {mark.facts.map((fact) => (
                    <li key={fact.key} className="flex items-start gap-2" data-fact={fact.key} data-yes={String(fact.yes)}>
                      <Icon d={fact.yes ? CHECK : fact.yes === false ? CLOSE : HELP} className={`mt-1 h-4 w-4 shrink-0 ${fact.yes ? "text-highland" : fact.yes === false ? "text-clay" : "text-slate"}`} />
                      <span className="min-w-0 wrap-anywhere"><span className="sr-only">{fact.yes ? w.yes : fact.yes === false ? w.no : w.unknown} </span>{factWords(t, lang, fact)}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
              {mark.said.map((said) => {
                const what = w[`say_${said.key}` as "say_legal"];
                return (
                  <div key={said.key} className="space-y-2">
                    <p className="flex items-start gap-2">
                      <Icon d={said.at ? CHECK : HELP} className={`mt-1 h-4 w-4 shrink-0 ${said.at ? "text-highland" : "text-slate"}`} />
                      <span className="min-w-0 wrap-anywhere"><span className="sr-only">{said.at ? w.yes : w.unknown} </span>{what}</span>
                    </p>
                    <LaunchSay said={said} what={what} lang={lang} t={words} />
                  </div>
                );
              })}
              {next ? (
                <div className="border-t border-line pt-2" data-next={mark.next}>
                  <p className="wrap-anywhere"><span className="font-semibold">{w.next}</span> {next.words}</p>
                  {next.page ? <PageLink href={next.page.href} className={LINK}>{next.page.label}</PageLink> : null}
                </div>
              ) : null}
              </section>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
