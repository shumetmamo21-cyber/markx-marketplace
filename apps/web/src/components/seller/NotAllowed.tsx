import type { Locale, Messages } from "@/lib/i18n";
import { BUTTON } from "@/lib/ui";

import { EmptyState } from "../EmptyState";
import { PageLink } from "../PageLink";

/** A screen of the shop that does not open now, never shown as an empty one
 * or as a form that can only be refused: this member's role does not allow it
 * (blueprint C.3), or the shop is not active. With the way back to the
 * overview, which is every member's. */
export function NotAllowed({ lang, sellerId, t, why = "permission_denied" }: { lang: Locale; sellerId: string; t: Pick<Messages, "apiErrors" | "seller">; why?: "permission_denied" | "seller_not_active" }) {
  return (
    <EmptyState as="h1" title={why === "seller_not_active" ? t.seller.addWhenActive : t.apiErrors.permission_denied}>
      <PageLink href={`/${lang}/seller/${sellerId}`} className={BUTTON}>{t.seller.navHome}</PageLink>
    </EmptyState>
  );
}
