
import { LOCALES } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { EmptyState } from "./EmptyState";
import { PageLink } from "./PageLink";

/** A page that is not there: what may have happened, and two ways on. Next
 * does not tell such a page its language, so both are written, and the one
 * that is not the page's own (`<html lang>`) is hidden from everyone. */
export async function PageNotFound() {
  const texts = await Promise.all(LOCALES.map(async (lang) => [lang, await getMessages(lang)] as const));
  return texts.map(([lang, t]) => (
    <div key={lang} lang={lang} className={lang === "am" ? "[:root:lang(en)_&]:hidden" : "[:root:lang(am)_&]:hidden"}>
      <EmptyState as="h1" title={t.errors.notFound} lead={t.errors.notFoundLead}>
        <PageLink href={`/${lang}`} className={BUTTON}>{t.errors.goHome}</PageLink>
        <PageLink href={`/${lang}/categories`} className={BUTTON_QUIET}>{t.home.allCategories}</PageLink>
      </EmptyState>
    </div>
  ));
}
