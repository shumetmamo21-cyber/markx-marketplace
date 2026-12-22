import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { CartView } from "@/components/CartView";
import { EmptyState } from "@/components/EmptyState";
import { PageLink } from "@/components/PageLink";
import { isLocale } from "@/lib/i18n";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { BUTTON } from "@/lib/ui";

export const metadata: Metadata = { robots: { index: false } };

export default async function CartPage({ params }: PageProps<"/[lang]/cart">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <h1 className="text-2xl font-extrabold">{t.cart.title}</h1>
      <CartView
        lang={lang}
        t={t.cart}
        conditions={t.condition}
        digital={t.digital}
        lite={lite}
        empty={
          <EmptyState title={t.cart.empty} lead={t.cart.emptyLead}>
            <PageLink href={`/${lang}`} className={BUTTON}>{t.cart.browse}</PageLink>
          </EmptyState>
        }
      />
    </div>
  );
}
