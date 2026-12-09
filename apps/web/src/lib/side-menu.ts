import type { Locale } from "./i18n";

// The side menu (D-118), as plain data, so its rules are tested without a
// browser. Whether a person is signed in or sells comes from the API
// (`/me`); every page the menu opens still asks the API itself.

export type CategoryNode = { slug: string; name: string; is_active: boolean; children: CategoryNode[] };

export type MenuCategory = { slug: string; name: string; depth: number; href: string };

/** Every active category, in the tree's order, each with its depth, linking
 * to its own page, which lists its products (those of its subcategories
 * included). */
export function menuCategories(lang: Locale, nodes: CategoryNode[], depth = 0): MenuCategory[] {
  return nodes
    .filter((node) => node.is_active)
    .flatMap((node) => [
      { slug: node.slug, name: node.name, depth, href: `/${lang}/c/${node.slug}` },
      ...menuCategories(lang, node.children, depth + 1),
    ]);
}

export type MenuPerson = { signedIn: boolean; hasShop: boolean };

export type MenuItemId = "account" | "orders" | "cart" | "becomeSeller" | "yourShop" | "help" | "signIn" | "signOut";

export type MenuItem = { id: MenuItemId; href: string | null };

/** The menu's own items after the categories, in the founder's order: your
 * account, your orders, the cart, becoming a seller (or your shop, for a
 * member of one), help, and signing in or out. The language choice sits
 * between the shop and help. Signing out is an action, not a link. */
export function menuItems(lang: Locale, person: MenuPerson): MenuItem[] {
  return [
    { id: "account", href: `/${lang}/account` },
    { id: "orders", href: `/${lang}/orders` },
    { id: "cart", href: `/${lang}/cart` },
    { id: person.hasShop ? "yourShop" : "becomeSeller", href: `/${lang}/seller` },
    { id: "help", href: `/${lang}/help` },
    person.signedIn ? { id: "signOut", href: null } : { id: "signIn", href: `/${lang}/sign-in` },
  ];
}

/** The same page in the other language: the address carries the language
 * (blueprint I.7). */
export function inLanguage(target: Locale, pathname: string, search = ""): string {
  const rest = pathname.replace(/^\/(am|en)(?=\/|$)/, "");
  return `/${target}${rest}${search && search !== "?" ? (search.startsWith("?") ? search : `?${search}`) : ""}`;
}
