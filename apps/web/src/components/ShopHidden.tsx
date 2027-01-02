import { fill, type Locale, type Messages } from "@/lib/i18n";
import { hideTexts } from "@/lib/report";
import { BUTTON_QUIET } from "@/lib/ui";

import { BringBack } from "./BringBack";
import { EmptyState } from "./EmptyState";
import { PageLink } from "./PageLink";

/** What a refusal of the API says of a shop that this person has hidden (D-216); null for any other. */
export function hiddenShop(error: unknown): { slug: string; name: string } | null {
  const { code, details } = (error as { error?: { code?: string; details?: { store_slug?: string; store_name?: string } } } | undefined)?.error ?? {};
  return code === "store_hidden" && details?.store_slug ? { slug: details.store_slug, name: details.store_name ?? "" } : null;
}

/** In the place of its page, and of a product of its own: that it is hidden, and the way back. */
export function ShopHidden({ shop, lang, t }: { shop: { slug: string; name: string }; lang: Locale; t: Messages }) {
  return (
    <div data-shop-hidden="">
      <EmptyState as="h1" title={fill(t.hidden.shopGone, { shop: shop.name })}>
        <BringBack of={{ slug: shop.slug }} about="" main t={hideTexts(t)} />
        <PageLink href={`/${lang}/hidden`} className={BUTTON_QUIET}>{t.hidden.toList}</PageLink>
      </EmptyState>
    </div>
  );
}
