import { notFound, redirect } from "next/navigation";

import { Checkout } from "@/components/Checkout";
import { EmptyState } from "@/components/EmptyState";
import { NeedsScript } from "@/components/NeedsScript";
import { NotForStaff } from "@/components/NotForStaff";
import { PageLink } from "@/components/PageLink";
import { checkoutErrors } from "@/lib/checkout-errors";
import { digitalWords } from "@/lib/checkout-steps";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { isLite } from "@/lib/lite-server";
import { getMessages } from "@/lib/messages";
import { getSignedIn } from "@/lib/session";
import { titled } from "@/lib/title";
import { BUTTON } from "@/lib/ui";
import { areasToChoose } from "@/lib/zones";

export const generateMetadata = ({ params }: PageProps<"/[lang]/checkout">) => titled(params, (t) => t.checkout.title);

export default async function CheckoutPage({ params }: PageProps<"/[lang]/checkout">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const me = await getSignedIn();
  if (!me) redirect(`/${lang}/sign-in?next=/${lang}/checkout`);
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
  if (me.session_kind === "staff") return <NotForStaff lang={lang} t={t} />;
  const api = await serverApi();
  const [addresses, zones] = await Promise.all([
    api.GET("/api/v1/me/addresses", {}),
    api.GET("/api/v1/delivery/zones", {}),
  ]);
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-2xl font-extrabold">{t.checkout.title}</h1>
      <NeedsScript words={t.cart.needsScript} />
      <Checkout
        lang={lang}
        t={{ checkout: t.checkout, cart: t.cart, apiErrors: checkoutErrors(t), digital: digitalWords("buyer", t.digital), steps: t.steps, opening: t.opening, place: t.place }}
        addresses={found(addresses)}
        zones={areasToChoose(found(zones))}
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
