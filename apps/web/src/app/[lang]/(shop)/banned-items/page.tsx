import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { isLocale } from "@/lib/i18n";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";

const GROUPS = ["weapons", "drugs", "counterfeit", "stolen", "pirated", "adult", "wildlife", "other"] as const;

export async function generateMetadata({ params }: PageProps<"/[lang]/banned-items">): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const t = await getMessages(lang);
  return publicPage({ lang, t, path: "/banned-items", title: t.banned.title });
}

// The things never sold on MarkX (D-114; PROVISIONAL P-114-2), shown to every
// shop before it lists. The restricted-goods check refuses a listing that
// names one; staff take down any that slip through.
export default async function BannedItemsPage({ params }: PageProps<"/[lang]/banned-items">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const b = (await getMessages(lang)).banned;
  return (
    <div className="mx-auto max-w-2xl space-y-4 pb-6">
      <h1 className="text-2xl font-extrabold">{b.title}</h1>
      <p className="text-slate">{b.lead}</p>
      <ul className="space-y-3">
        {GROUPS.map((key) => (
          <li key={key} className="rounded-card border border-line bg-white p-4">
            <h2 className="font-bold">{b[key]}</h2>
            <p className="text-sm text-slate">{b[`${key}Examples`]}</p>
          </li>
        ))}
      </ul>
      <p>{b.report}</p>
    </div>
  );
}
