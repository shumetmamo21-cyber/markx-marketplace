import { BottomNav } from "@/components/BottomNav";
import { RecoveryWarning } from "@/components/RecoveryWarning";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { serverApi } from "@/lib/api/server";
import { shownAs } from "@/lib/email-sign-in";
import { isLocale, type Locale } from "@/lib/i18n";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { menuCategories } from "@/lib/side-menu";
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
  const [t, me, lite, categories] = await Promise.all([getMessages(lang), getMe(), isLite(), categoriesFor(lang)]);
  const person = me ? { who: shownAs(me), hasShop: me.sellers.length > 0 } : null;
  return (
    <>
      <SiteHeader lang={lang} t={t} person={person} categories={categories} />
      <RecoveryWarning pending={me?.recovery_pending} lang={lang} t={t.account} />
      <main id="main" className="mx-auto max-w-6xl px-4 py-6">
        {children}
      </main>
      <SiteFooter t={t} lang={lang} lite={lite} />
      <BottomNav lang={lang} t={t} />
    </>
  );
}
