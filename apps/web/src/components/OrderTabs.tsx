import type { Locale, Messages } from "@/lib/i18n";

import { BUTTON_QUIET } from "@/lib/ui";

import { PageLink } from "./PageLink";
import { Tabs } from "./Tabs";

/** The buyer's orders, all, those to receive and those to review (D-124),
 * on top of each of the three, with how many wait (no number where that
 * could not be read). What waits for a review is counted in products, not in
 * orders (PROVISIONAL P-124-2): each product gets a review of its own. */
export function OrderTabs({ lang, here, toReceive, toReview, t }: { lang: Locale; here: "all" | "to_receive" | "to_review"; toReceive?: number; toReview?: number; t: Pick<Messages, "orders" | "account"> }) {
  return (
    <Tabs
      label={t.orders.views}
      tabs={[
        { href: `/${lang}/orders`, text: t.account.allOrders, here: here === "all" },
        { href: `/${lang}/orders?show=to_receive`, text: t.account.toReceive, here: here === "to_receive", count: toReceive },
        { href: `/${lang}/reviews`, text: t.account.toReview, here: here === "to_review", count: toReview },
      ]}
    />
  );
}

/** Under a page of orders, the buyer's or a shop's: on to the older ones, and
 * from there back to the newest. */
export function OlderOrders({ newest, older, t }: { newest: string | null; older: string | null; t: Messages["orders"] }) {
  if (!newest && !older) return null;
  return (
    <nav aria-label={t.title} className="flex flex-wrap justify-center gap-3">
      {newest ? <PageLink href={newest} className={BUTTON_QUIET}>{t.newest}</PageLink> : null}
      {older ? <PageLink href={older} className={BUTTON_QUIET}>{t.older}</PageLink> : null}
    </nav>
  );
}
