import type { Locale, Messages } from "@/lib/i18n";
import type { PublishedRule } from "@/lib/published-rules";
import { isRuleKind } from "@/lib/rule-text";

import { PageLink } from "./PageLink";
import { Wordmark } from "./Wordmark";

const LINK = "inline-flex min-h-12 min-w-12 items-center hover:underline";

// The lite-mode switch (C-12; D-107) is a plain link drawn here on the
// server: no script. The switch route goes back to the page it came from.
// `rules`: the texts of MarkX's rules that are published (D-153); none until the founder does.
export function SiteFooter({ t, lang, lite = false, rules = [] }: { t: Messages; lang?: Locale; lite?: boolean; rules?: readonly PublishedRule[] }) {
  return (
    <footer className="site-footer on-dark mt-12 bg-pine pb-20 text-white md:pb-0">
      <div className="tibeb" aria-hidden="true" />
      <div className="mx-auto grid max-w-6xl gap-x-12 gap-y-4 px-4 py-8 text-sm md:grid-cols-2">
        <div className="space-y-2">
          <p><Wordmark label={t.brand.tagline} white /></p>
          <p className="max-w-prose opacity-90">{t.footer.about}</p>
          {process.env.NODE_ENV !== "production" ? <p className="opacity-70">{t.footer.demo}</p> : null}
        </div>
        {lang ? (
          <ul className="grid grid-cols-2 gap-x-6">
            <li><PageLink href={`/${lang}/help`} className={LINK}>{t.help.title}</PageLink></li>
            <li><PageLink href={`/${lang}/seller`} className={LINK}>{t.nav.sell}</PageLink></li>
            {/* What may never be sold (D-114), for buyers and shops alike. */}
            <li><PageLink href={`/${lang}/banned-items`} className={LINK}>{t.banned.footer}</PageLink></li>
            {rules.map(({ kind }) => (isRuleKind(kind) ? <li key={kind}><PageLink href={`/${lang}/rules/${kind}`} className={LINK}>{t.rules.names[kind]}</PageLink></li> : null))}
            <li>
              {lite ? <span className="block font-semibold">{t.lite.state}</span> : null}
              <a href={`/${lang}/lite?on=${lite ? "0" : "1"}`} rel="nofollow" className={LINK}>{lite ? t.lite.off : t.lite.on}</a>
            </li>
          </ul>
        ) : null}
      </div>
    </footer>
  );
}
