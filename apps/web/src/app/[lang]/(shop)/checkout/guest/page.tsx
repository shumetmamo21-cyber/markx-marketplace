import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { GuestCheckout } from "@/components/GuestCheckout";
import { NeedsScript } from "@/components/NeedsScript";
import { PageLink } from "@/components/PageLink";
import { checkoutErrors } from "@/lib/checkout-errors";
import { digitalWords } from "@/lib/checkout-steps";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { turnstileSiteKey } from "@/lib/bot-check";
import { formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getGuestCheckoutTerms, getMe } from "@/lib/session";
import { isLite } from "@/lib/lite-server";
import { keepErrors } from "@/lib/page-errors";
import { titled } from "@/lib/title";
import { BUTTON, LINK } from "@/lib/ui";
import { areasToChoose } from "@/lib/zones";

export const generateMetadata = ({ params }: PageProps<"/[lang]/checkout/guest">) => titled(params, (t) => t.guest.title);

// Ordering as a guest (C-07, D-108): for a buyer without Telegram, or anyone
// while Telegram is blocked. A signed-in person checks out from their account.
export default async function GuestCheckoutPage({ params }: PageProps<"/[lang]/checkout/guest">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  if (await getMe()) redirect(`/${lang}/checkout`);
  const [t, lite] = await Promise.all([getMessages(lang), isLite()]);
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
  const zones = found(await api.GET("/api/v1/delivery/zones", {}));
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <NeedsScript words={t.cart.needsScript} />
      <GuestCheckout
        lang={lang}
        t={{ guest: t.guest, checkout: t.checkout, cart: t.cart, apiErrors: { ...checkoutErrors(t), ...keepErrors(t) }, digital: digitalWords("guest", t.digital), steps: t.steps, opening: t.opening, place: t.place, keep: t.keep }}
        zones={areasToChoose(zones)}
        terms={terms}
        lite={lite}
        intro={
          <header className="space-y-2">
            <h1 className="text-2xl font-extrabold">{t.guest.title}</h1>
            <p className="text-slate">{t.guest.lead}</p>
            <p className="text-sm text-slate">{fill(t.guest.limit, { amount: formatPrice(terms.max_order_value_santim, lang) })}</p>
            <PageLink href={signIn} className={LINK}>{t.guest.signInInstead}</PageLink>
          </header>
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
