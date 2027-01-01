import { notFound, redirect } from "next/navigation";

import { Checkout } from "@/components/Checkout";
import { EmptyState } from "@/components/EmptyState";
import { NeedsScript } from "@/components/NeedsScript";
import { atMostAtFirst, NewBuyers, notNew } from "@/components/NewBuyers";
import { NotForStaff } from "@/components/NotForStaff";
import { PageLink } from "@/components/PageLink";
import { checkoutErrors } from "@/lib/checkout-errors";
import { digitalWords } from "@/lib/checkout-steps";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { myPlace } from "@/lib/here";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { cartAtCheckout, stepsOfCheckout } from "@/lib/order-words";
import { getSignedIn } from "@/lib/session";
import { titled } from "@/lib/title";
import { BUTTON } from "@/lib/ui";
import { finderWords } from "@/lib/place-words";

export const generateMetadata = ({ params }: PageProps<"/[lang]/checkout">) => titled(params, (t) => t.checkout.title);

export default async function CheckoutPage({ params }: PageProps<"/[lang]/checkout">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const me = await getSignedIn();
  if (!me) redirect(`/${lang}/sign-in?next=/${lang}/checkout`);
  const t = await getMessages(lang);
  if (me.session_kind === "staff") return <NotForStaff lang={lang} t={t} />;
  const api = await serverApi();
  const [addresses, mine, cart, most] = await Promise.all([api.GET("/api/v1/me/addresses", {}), myPlace(), api.GET("/api/v1/cart", { params: { query: { lang } } }), notNew(me) ? null : atMostAtFirst()]);
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-2xl font-extrabold">{t.checkout.title}</h1>
      <NeedsScript words={t.cart.needsScript} />
      <NewBuyers most={most} santim={cart.data?.items_total_santim ?? 0} lang={lang} t={t} />
      <Checkout
        lang={lang}
        t={{ checkout: t.checkout, cart: cartAtCheckout(t.cart), apiErrors: checkoutErrors(t), digital: digitalWords("buyer", t.digital), steps: stepsOfCheckout(t.steps), opening: t.opening, place: t.place, time: t.time, town: finderWords(t.town) }}
        addresses={found(addresses)}
        mine={mine}
        me={{ name: me.name, phone: me.phone }}
        empty={
          <EmptyState title={t.cart.empty} lead={t.cart.emptyLead}>
            <PageLink href={`/${lang}`} className={BUTTON}>{t.cart.browse}</PageLink>
          </EmptyState>
        }
      />
    </div>
  );
}
