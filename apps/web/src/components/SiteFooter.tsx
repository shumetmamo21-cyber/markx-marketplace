import { Suspense, type ReactNode } from "react";

import type { Locale, Messages } from "@/lib/i18n";
import type { PublishedRule } from "@/lib/published-rules";
import { isRuleKind } from "@/lib/rule-text";

import { LanguageSwitch } from "./LanguageSwitch";
import { PageLink } from "./PageLink";
import { Wordmark } from "./Wordmark";

const LINK = "inline-flex min-h-12 min-w-12 items-center hover:underline";

/** The foot of every page (D-179): what people look for there, in four groups. Every link
 * leads to the page, or the place on a page, that answers what its words promise, and
 * nothing is named that MarkX does not have. `rules`: the texts of MarkX's rules that are
 * published (D-153); none until the founder does. */
export function SiteFooter({ t, lang, rules = [] }: { t: Messages; lang?: Locale; rules?: readonly PublishedRule[] }) {
  const f = t.footer;
  const to = (path: string, words: string) => <PageLink href={`/${lang}${path}`} className={LINK}>{words}</PageLink>;
  const groups: [string, string, ReactNode[]][] = [
    ["buy", f.buy, [to("/search", f.allProducts), to("/categories", f.categories), to("/search?sort=newest", f.newest), to("/ask", f.ask)]],
    ["orders", f.orders, [to("/lost-order", f.findOrder), to("/help#delivery-and-payment", f.deliveryAndPayment), to("/help#returns-and-problems", f.returnsAndProblems)]],
    ["sell", f.sell, [to("/seller", f.openShop), to("/selling", f.howSelling), to("/selling#fee", f.whatItCosts)]],
    ["markx", t.brand.wordmark, [
      to("/help", f.help),
      ...rules.map(({ kind }) => (isRuleKind(kind) ? to(`/rules/${kind}`, t.rules.names[kind]) : null)),
      lang ? <Suspense fallback={null}><LanguageSwitch lang={lang} label={t.nav.language} title={t.nav.languageLabel} className={LINK} /></Suspense> : null,
    ]],
  ];
  return (
    <footer className="site-footer on-dark mt-12 bg-pine pb-20 text-white md:pb-0">
      <div className="mx-auto max-w-6xl px-4 pt-6 text-sm">
        {lang ? (
          <div className="grid grid-cols-2 gap-x-6 gap-y-4 max-[16rem]:grid-cols-1 md:grid-cols-4">
            {groups.map(([id, title, links]) => (
              <nav key={id} aria-labelledby={`foot-${id}`}>
                <h2 id={`foot-${id}`} className="py-2 text-base font-bold">{title}</h2>
                <ul>{links.map((link, index) => (link ? <li key={index}>{link}</li> : null))}</ul>
              </nav>
            ))}
          </div>
        ) : null}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-1 border-t border-white/25 py-4">
          <p><Wordmark label={t.brand.tagline} white /></p>
          <p>{f.everywhere}</p>
          {process.env.NODE_ENV !== "production" ? <p className="opacity-70">{f.demo}</p> : null}
        </div>
      </div>
    </footer>
  );
}
