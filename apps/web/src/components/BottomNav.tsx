import { accountHref } from "@/lib/account-parts";
import type { Locale, Messages } from "@/lib/i18n";
import { CART, GRID, HOME, PERSON, RECEIPT } from "@/lib/icons";

import { BottomNavLink } from "./BottomNavLink";

// Thumb reach on a phone (blueprint I.4): every item has a text label, and
// the page the person is on is marked (D-123).
export function BottomNav({ lang, t }: { lang: Locale; t: Messages }) {
  const items = [
    { href: `/${lang}`, label: t.nav.home, icon: HOME },
    { href: `/${lang}/categories`, label: t.nav.categories, icon: GRID },
    { href: `/${lang}/cart`, label: t.nav.cart, icon: CART },
    // The purchases to review are a part of the orders (D-124).
    { href: `/${lang}/orders`, label: t.nav.orders, icon: RECEIPT, also: `/${lang}/reviews` },
    { href: accountHref(lang, "menu"), label: t.nav.account, icon: PERSON },
  ];
  return (
    <nav aria-label={t.nav.pages} className="bottom-bar fixed inset-x-0 bottom-0 z-20 border-t border-line bg-white pb-[env(safe-area-inset-bottom)] shadow-bar md:hidden">
      <ul className="grid grid-cols-5">
        {items.map((item) => (
          <li key={item.href}><BottomNavLink {...item} /></li>
        ))}
      </ul>
    </nav>
  );
}
