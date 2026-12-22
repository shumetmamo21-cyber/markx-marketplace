import type { Locale, Messages } from "@/lib/i18n";

import { EmptyState } from "./EmptyState";
import { SignOutButton } from "./SignOutButton";

/** What a buyer's own pages say to someone signed in as MarkX staff, whom the
 * API refuses there (D-124): staff powers and shopping never mix in one
 * session (blueprint C.1). Not "you have no orders", and not a fault. */
export function NotForStaff({ lang, t }: { lang: Locale; t: Messages }) {
  return (
    <EmptyState as="h1" title={t.orders.staffOnly}>
      <SignOutButton label={t.auth.signOut} home={`/${lang}`} />
    </EmptyState>
  );
}
