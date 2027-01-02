import { notFound } from "next/navigation";

import { CartView } from "@/components/CartView";
import { EmptyState } from "@/components/EmptyState";
import { NeedsScript } from "@/components/NeedsScript";
import { NotForStaff } from "@/components/NotForStaff";
import { atMostAtFirst, notNew } from "@/components/NewBuyers";
import { PageLink } from "@/components/PageLink";
import { myPlace } from "@/lib/here";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { formatPrice } from "@/lib/price";
import { getMe } from "@/lib/session";
import { titled } from "@/lib/title";
import { BUTTON } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/cart">) => titled(params, (t) => t.cart.title);

export default async function CartPage({ params }: PageProps<"/[lang]/cart">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, me, mine] = await Promise.all([getMessages(lang), getMe(), myPlace()]);
  if (me?.session_kind === "staff") return <NotForStaff lang={lang} t={t} />;
  const most = notNew(me) ? null : await atMostAtFirst();
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-2xl font-extrabold">{t.cart.title}</h1>
      <NeedsScript words={t.cart.needsScript} />
      <CartView
        lang={lang}
        t={t.cart}
        conditions={t.condition}
        digital={t.digital}
        opening={t.opening}
        time={t.time}
        place={mine}
        newBuyers={most === null ? undefined : { most, words: fill(t.cart.newBuyers, { amount: formatPrice(most, lang) }) }}
        empty={
          <EmptyState title={t.cart.empty} lead={t.cart.emptyLead}>
            <PageLink href={`/${lang}`} className={BUTTON}>{t.cart.browse}</PageLink>
          </EmptyState>
        }
      />
    </div>
  );
}
