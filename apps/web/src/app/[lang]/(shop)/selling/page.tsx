import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PageLink } from "@/components/PageLink";
import { PrintButton } from "@/components/PrintButton";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { addisDay, formatDate } from "@/lib/format";
import { guideSteps } from "@/lib/guide";
import { fill, isLocale } from "@/lib/i18n";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { publishedRules } from "@/lib/published-rules";
import { publicOrigin } from "@/lib/share";
import { CARD, HEADING, LINK } from "@/lib/ui";

export async function generateMetadata({ params }: PageProps<"/[lang]/selling">): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const t = await getMessages(lang);
  return publicPage({ lang, t, path: "/selling", title: t.guide.title, description: t.guide.lead });
}

// Without the bars around it, the steps two and two, and no step cut in half: a few
// pages of A4 that can be handed to a shop. Here and not in the site's own styles, which
// every page carries.
const ON_PAPER = `@media print {
  @page { size: A4; margin: 12mm; }
  body { font-size: 9.5pt; line-height: 1.35; }
  header, footer, nav, [data-screen] { display: none !important; }
  main { max-width: none !important; padding: 0 !important; }
  [data-steps] { display: block !important; columns: 2; column-gap: 8mm; }
  [data-steps] > li { break-inside: avoid; margin: 0 0 4mm; padding: 3mm !important; box-shadow: none !important; }
  [data-steps] img { width: 30mm !important; float: right; margin: 0 0 2mm 3mm !important; }
}
@media screen { [data-paper] { display: none; } }`;

// "Selling on MarkX, step by step" (D-142): for somebody who has never sold online. The
// pictures are the real pages with made-up data (e2e/selling-guide.mjs draws them).
export default async function SellingPage({ params }: PageProps<"/[lang]/selling">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const g = t.guide;
  const rules = found(await (await serverApi()).GET("/api/v1/help", {}));
  const terms = (await publishedRules()).some((rule) => rule.kind === "shops");
  const steps = guideSteps(t, lang, rules);
  const origin = publicOrigin(process.env);
  return (
    <div className="space-y-6 pb-6">
      <style>{ON_PAPER}</style>
      <div className="space-y-3">
        <h1 className="text-2xl font-extrabold">{g.title}</h1>
        <p className="max-w-3xl text-slate">{g.lead}</p>
        <p data-paper="" className="text-sm">{fill(g.printed, { address: `${origin ?? ""}/${lang}/selling`, date: formatDate(addisDay(), lang) })}</p>
        <div data-screen="" className="flex flex-wrap items-center gap-4"><PrintButton label={g.print} /></div>
      </div>
      <nav aria-labelledby="steps" className={`${CARD} space-y-1 p-4`}>
        <h2 id="steps" className={HEADING}>{g.contents}</h2>
        <ol className="grid gap-x-6 sm:grid-cols-2 lg:grid-cols-3">
          {steps.map((step, index) => <li key={step.id}><a href={`#${step.id}`} className={LINK}>{index + 1}. {step.title}</a></li>)}
        </ol>
      </nav>
      <ol data-steps="" className="grid gap-4 lg:grid-cols-2">
        {steps.map((step, index) => (
          <li key={step.id} id={step.id} className={`${CARD} scroll-mt-28 p-4 sm:flow-root`}>
            <p className="text-sm font-semibold text-highland">{fill(g.step, { number: index + 1 })}</p>
            <h2 className={HEADING}>{step.title}</h2>
            {/* eslint-disable-next-line @next/next/no-img-element -- drawn once at the size it is shown (D-142) */}
            <img src={`/guide/${step.id}-${lang}.webp`} width={360} height={560} loading="lazy" decoding="async" alt={fill(g.picture, { title: step.title })} className="mx-auto my-3 h-auto w-56 rounded-card border border-line sm:float-right sm:mb-2 sm:mt-0 sm:ml-4 sm:w-44" />
            <ul className="mt-2 space-y-2">{step.lines.map((line) => <li key={line}>{line}</li>)}</ul>
            {step.id === "never" ? <PageLink href={`/${lang}/banned-items`} className={LINK} data-screen="">{g.neverLink}</PageLink> : null}
          </li>
        ))}
      </ol>
      <section data-screen="" aria-labelledby="more" className="space-y-1 rounded-card border border-line bg-mint p-4">
        <h2 id="more" className={HEADING}>{g.moreTitle}</h2>
        <p>{g.more}</p>
        <div className="flex flex-wrap gap-x-6">
          <PageLink href={`/${lang}/seller`} className={LINK}>{t.menu.becomeSeller}</PageLink>
          {terms ? <PageLink href={`/${lang}/rules/shops`} className={LINK}>{t.rules.names.shops}</PageLink> : null}
          <PageLink href={`/${lang}/help`} className={LINK}>{t.menu.help}</PageLink>
        </div>
      </section>
    </div>
  );
}
