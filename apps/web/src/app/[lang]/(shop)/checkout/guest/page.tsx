import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { GuestCheckout } from "@/components/GuestCheckout";
import { NeedsScript } from "@/components/NeedsScript";
import { roomHere, RoomWords } from "@/components/NewBuyers";
import { PageLink } from "@/components/PageLink";
import { serverApi } from "@/lib/api/server";
import { guestErrors } from "@/lib/checkout-errors";
import { digitalWords } from "@/lib/checkout-steps";
import { turnstileSiteKey } from "@/lib/bot-check";
import { formatPrice } from "@/lib/format";
import { myPlace } from "@/lib/here";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { cartAtCheckout, guestAtCheckout, stepsOfCheckout } from "@/lib/order-words";
import { getGuestCheckoutTerms, getMe } from "@/lib/session";
import { keepErrors } from "@/lib/page-errors";
import { titled } from "@/lib/title";
import { BUTTON, LINK } from "@/lib/ui";
import { finderWords } from "@/lib/place-words";
import { linesOf, unitWords } from "@/lib/units";

export const generateMetadata = ({ params }: PageProps<"/[lang]/checkout/guest">) => titled(params, (t) => t.guest.title);

// Ordering as a guest (C-07, D-108): for a buyer without Telegram, or anyone
// while Telegram is blocked. A signed-in person checks out from their account.
export default async function GuestCheckoutPage({ params }: PageProps<"/[lang]/checkout/guest">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  if (await getMe()) redirect(`/${lang}/checkout`);
  const t = await getMessages(lang);
  const terms = await getGuestCheckoutTerms();
  const signIn = `/${lang}/sign-in?next=/${lang}/checkout`;
  if (!terms.enabled) {
    return (
      <div className="mx-auto max-w-2xl space-y-4">
        <h1 className="text-2xl font-extrabold">{t.guest.title}</h1>
        <p role="alert" className="font-semibold">{t.guest.unavailable}</p>
        <PageLink href={signIn} className={BUTTON}>{t.auth.title}</PageLink>
      </div>
    );
  }
  const api = await serverApi();
  const [mine, cart, room] = await Promise.all([myPlace(), api.GET("/api/v1/cart", { params: { query: { lang } } }), roomHere(lang)]);
  // Higher once the own number is confirmed here (D-215).
  const most = { ...terms, max_order_value_santim: room?.at_most_santim ?? terms.max_order_value_santim };
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <NeedsScript words={t.cart.needsScript} />
      <RoomWords room={room} lang={lang} />
      <GuestCheckout
        lang={lang}
        t={{ guest: guestAtCheckout(t.guest), checkout: t.checkout, cart: cartAtCheckout(t.cart), apiErrors: { ...guestErrors(t), ...keepErrors(t) }, digital: digitalWords("guest", t.digital), steps: stepsOfCheckout(t.steps), opening: t.opening, place: t.place, keep: t.keep, time: t.time, town: finderWords(t.town), units: unitWords(t, linesOf(cart.data)) }}
        mine={mine}
        terms={most}
        intro={<h1 className="text-2xl font-extrabold">{t.guest.title}</h1>}
        more={
          <>
            <p className="text-sm text-slate">{fill(t.guest.limit, { amount: formatPrice(most.max_order_value_santim, lang) })}</p>
            <PageLink href={signIn} className={LINK}>{t.guest.signInInstead}</PageLink>
          </>
        }
        empty={
          <EmptyState title={t.cart.empty} lead={t.cart.emptyLead}>
            <PageLink href={`/${lang}`} className={BUTTON}>{t.cart.browse}</PageLink>
          </EmptyState>
        }
        // The public Turnstile site key, read when the page is served (D-085);
        // none while the check is switched off (D-111).
        siteKey={turnstileSiteKey()}
      />
    </div>
  );
}
