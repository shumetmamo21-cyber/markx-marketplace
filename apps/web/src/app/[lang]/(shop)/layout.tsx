import { BottomNav } from "@/components/BottomNav";
import { OpeningScreen } from "@/components/OpeningScreen";
import { RecoveryWarning } from "@/components/RecoveryWarning";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { serverApi } from "@/lib/api/server";
import { cookieName, isSecure } from "@/lib/cookies";
import { shownAs } from "@/lib/email-sign-in";
import { isLocale, type Locale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { publishedRules } from "@/lib/published-rules";
import { getCartCount, getMe } from "@/lib/session";
import { openShop } from "@/lib/shops";
import { menuCategories } from "@/lib/side-menu";
import { cookies } from "next/headers";
import { notFound } from "next/navigation";

// Every category for the side menu's "Shop by category" (D-118). Without the
// API the menu still opens, with its other items.
async function categoriesFor(lang: Locale) {
  try {
    const api = await serverApi();
    const { data } = await api.GET("/api/v1/catalog/categories", { params: { query: { lang } } });
    return menuCategories(lang, data ?? []);
  } catch {
    return [];
  }
}

export default async function ShopLayout({ children, params }: LayoutProps<"/[lang]">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, me, categories, cartItems, rules] = await Promise.all([getMessages(lang), getMe(), categoriesFor(lang), getCartCount(), publishedRules()]);
  // For whom this page is made: what the tab is, it says itself (`lib/shell.ts`, D-204).
  const app = (await cookies()).has(cookieName("shell", isSecure()));
  const person = me ? { who: shownAs(me), shopId: openShop(me.sellers)?.seller_id ?? null } : null;
  return (
    // The footer stands at the bottom of the screen when a page is short.
    <div className="flex min-h-dvh flex-col">
      <SiteHeader lang={lang} t={t} person={person} categories={categories} cartItems={cartItems} />
      <RecoveryWarning pending={me?.recovery_pending} lang={lang} t={t.account} />
      <main id="main" data-app={app ? "1" : ""} className="mx-auto w-full max-w-6xl flex-1 px-4 py-4 md:py-6">
        {children}
      </main>
      <SiteFooter t={t} lang={lang} rules={rules} />
      <BottomNav lang={lang} t={t} />
      <OpeningScreen label={t.nav.opening} />
    </div>
  );
}
