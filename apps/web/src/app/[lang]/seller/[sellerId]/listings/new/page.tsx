import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ListingForm } from "@/components/seller/ListingForm";
import { serverApi } from "@/lib/api/server";
import { flattenCategories } from "@/lib/categories";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";

export const metadata: Metadata = { robots: { index: false } };

// List anything legal from a phone (D-114): the list of things never sold
// is part of the form, before the button.
export default async function NewListingPage({ params }: PageProps<"/[lang]/seller/[sellerId]/listings/new">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const tree = await api.GET("/api/v1/catalog/categories", { params: { query: { lang } } });
  const l = t.listings;
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <p><Link href={`/${lang}/seller/${sellerId}/listings`} className="inline-flex min-h-12 items-center font-semibold underline">{l.title}</Link></p>
      <h1 className="text-2xl font-extrabold">{l.new}</h1>
      <p className="text-slate">{l.newLead}</p>
      <ListingForm
        lang={lang}
        sellerId={sellerId}
        categories={flattenCategories(tree.data ?? []).map((c) => ({ id: c.id, label: c.label }))}
        t={{ listings: t.listings, banned: t.banned, condition: t.condition, apiErrors: t.apiErrors, digital: t.digital }}
      />
    </div>
  );
}
