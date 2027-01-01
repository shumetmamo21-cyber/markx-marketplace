import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { LOCALES } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

/** An order without an account whose link opens nothing any more (D-206): what may have happened, and the
 * way to its open orders. In both languages, as every page that is not there (`PageNotFound`). */
export default async function OrderNotHere() {
  const texts = await Promise.all(LOCALES.map(async (lang) => [lang, await getMessages(lang)] as const));
  return texts.map(([lang, t]) => (
    <div key={lang} lang={lang} className={lang === "am" ? "[:root:lang(en)_&]:hidden" : "[:root:lang(am)_&]:hidden"} data-order-gone="">
      <EmptyState as="h1" title={t.errors.orderGone} lead={t.errors.orderGoneLead}>
        <PageLink href={`/${lang}/lost-order`} className={BUTTON}>{t.lostOrder.title}</PageLink>
        <PageLink href={`/${lang}`} className={BUTTON_QUIET}>{t.errors.goHome}</PageLink>
      </EmptyState>
    </div>
  ));
}
