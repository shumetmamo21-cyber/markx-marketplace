import { notFound } from "next/navigation";

import { LeavingPage } from "@/components/LeavingPage";
import { isLocale } from "@/lib/i18n";
import { titled } from "@/lib/title";

export const generateMetadata = ({ params }: PageProps<"/[lang]/delete-account">) => titled(params, (t) => t.leaving.title);

// The one page that does it, on the site and in the app, signed in or not: Google asks for an address
// that works without the app (D-204).
export default async function DeleteAccountPage({ params }: PageProps<"/[lang]/delete-account">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  return <LeavingPage lang={lang} />;
}
