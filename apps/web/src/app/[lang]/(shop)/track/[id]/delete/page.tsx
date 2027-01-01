import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { LeavingPage } from "@/components/LeavingPage";
import { isLocale } from "@/lib/i18n";
import { ONLY_MARKX_AND_PICTURE } from "@/lib/link-card";
import { titled } from "@/lib/title";

export async function generateMetadata({ params }: PageProps<"/[lang]/track/[id]/delete">): Promise<Metadata> {
  // Whoever has the address has the order: it is given to nobody (D-048).
  return { ...(await titled(params, (t) => t.leaving.orderLink)), openGraph: ONLY_MARKX_AND_PICTURE, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

// The name, number and place of an order without an account are taken off it (D-204), by whoever has
// its link, which is all that a guest has.
export default async function DeleteFromOrderPage({ params, searchParams }: PageProps<"/[lang]/track/[id]/delete">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  const raw = await searchParams;
  const one = (name: string) => (Array.isArray(raw[name]) ? raw[name][0] : raw[name]) ?? "";
  const expires = Number.parseInt(one("expires"), 10);
  if (!Number.isFinite(expires) || one("signature").length < 20) notFound();
  return <LeavingPage lang={lang} link={{ id, expires, signature: one("signature"), code: /^[A-Z0-9-]{4,20}$/.test(one("code")) ? one("code") : "" }} />;
}
