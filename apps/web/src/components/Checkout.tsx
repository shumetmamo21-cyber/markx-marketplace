"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useRef, useState } from "react";

import { browserApi } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { recountCart } from "@/lib/cart-count";
import { cartChanged, checkoutStage, refusalWords, type DigitalWords } from "@/lib/checkout-steps";
import { checkoutReady, DIGITAL_PAYMENTS } from "@/lib/digital-checkout";
import { isTyped } from "@/lib/forms";
import { apiErrorText, type ErrorTexts, type Locale, type Messages } from "@/lib/i18n";
import { PLUS } from "@/lib/icons";
import { paymentLabels } from "@/lib/labels";
import { type MyPlace, placeOf, rememberPlace } from "@/lib/my-place";
import { tellNextPage } from "@/lib/next-page";
import type { CartAtCheckout, StepsOfCheckout } from "@/lib/order-words";
import { type Method, useOrdering } from "@/lib/ordering";
import { refusedNumber } from "@/lib/phone";
import { CHOICE, LINK } from "@/lib/ui";
import type { FinderWords } from "@/lib/place-words";

import { CartFirst, CheckoutFrame, CheckoutItems, CheckoutLoading, CheckoutProblem, CheckoutStep, DeliveryChoices, Emptied, Field, GoOn, HowItComes, isMade, NextNeeded, PaymentChoices, ReviewLate, SignInAgain, SoFar } from "./CheckoutParts";
import { DoneLine } from "./DoneLine";
import { Icon } from "./Icon";
import { NewAddress } from "./NewAddress";
import { PageLink } from "./PageLink";
import { ProblemNotice } from "./Resilience";
import { isStopped, StopsDelivery } from "./StopsDelivery";
import { bringAlong } from "./useLater";

type Schemas = components["schemas"];
type Address = Schemas["AddressOut"];
type Payment = Schemas["CheckoutIn"]["payment_method"];

const PAYMENTS: Payment[] = ["cash", "telebirr", "bank_transfer", "ethqr"];

// Four short steps (blueprint I.5), with what the order comes to beside them
// (D-124); what becomes of the order on its way through them is `useOrdering`.
// A cart of digital items (D-115) needs no address: nothing is carried, it is
// paid to the shop before release, so never in cash, and the review step shows
// the digital order notice the API sends. `empty`: what the page says while
// nothing is in the cart. `mine`: where the buyer said that goods should go
// (D-180): an address there stands chosen, and without one the form for it is
// open, so that nothing is priced for another town than the pages said.
// `me`: the name and the number of the account, for whoever picks everything up and has no address
// (D-187).
export function Checkout({ lang, t, addresses: initial, mine, me, empty }: { lang: Locale; t: ErrorTexts & Pick<Messages, "checkout" | "opening" | "place" | "time"> & { cart: CartAtCheckout; steps: StepsOfCheckout; town: FinderWords; digital: DigitalWords<"buyer"> }; addresses: Address[]; mine: MyPlace | null; me: { name: string | null; phone: string | null }; empty: ReactNode }) {
  const c = t.checkout;
  const d = t.digital;
  const router = useRouter();
  const [addresses, setAddresses] = useState(initial);
  const [addressId, setAddressId] = useState((mine ? initial.find((one) => one.zone_code === mine.zone) : initial[0])?.id ?? "");
  // The form for a new address: open while there is none; false once it was
  // closed again with its own button.
  const [adding, setAdding] = useState<boolean | null>(!addressId || null);
  const [saved, setSaved] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const [payment, setPayment] = useState<Payment>("cash");

  // Who comes for it where everything is picked up (D-187), once somebody has typed there.
  const [typed, setTyped] = useState<{ recipient_name: string; phone: string } | null>(null);

  const address = addresses.find((a) => a.id === addressId);
  const known = address ?? addresses[0];
  const who = typed ?? { recipient_name: known?.recipient_name ?? me.name ?? "", phone: known?.phone ?? me.phone ?? "" };
  const zone = address?.is_served ? address.zone_code : undefined;
  const goesTo = (nothingCarried: boolean, picked: boolean) => (picked ? { pick_up: who } : { address_id: nothingCarried ? null : addressId });
  // Neither a digital item nor what a bus brings is paid in cash (D-115, D-180).
  const paidBy = (noCash: boolean) => (!noCash || DIGITAL_PAYMENTS.includes(payment) ? payment : (DIGITAL_PAYMENTS[0] ?? "telebirr"));
  const { cart, cartZone, cartFailed, digital, groups, methods, how, pickUp, collected, review, problem, tried, busy, readCart, look, place, change, choose, repay } = useOrdering<Schemas["OrderOut"]>({
    lang,
    zone,
    given: JSON.stringify([addressId, payment, who]),
    session: () => browserApi.GET("/api/v1/me"),
    offered: (group) => group.delivery_options ?? [],
    none: "shop_collection",
    price: (deliveries, nothingCarried, picked) => browserApi.POST("/api/v1/checkout/quote", { params: { query: { lang } }, body: { ...goesTo(nothingCarried, picked), deliveries } }),
    order: (made, nothingCarried, picked) => {
      const body = { ...made, ...goesTo(nothingCarried, picked), payment_method: paidBy(nothingCarried || made.deliveries.some(({ method }) => method === "transport")) };
      return () => browserApi.POST("/api/v1/checkout", { params: { query: { lang } }, body });
    },
    says: (answer, picked, gone) => {
      // Who picks it up is typed here (D-187): a number that is none is named, as in an address.
      const code = picked ? refusedNumber(answer, who.phone) : answer;
      return { code, text: refusalWords(t, code, gone, apiErrorText(t, code)) };
    },
    done: (order, older) => {
      void recountCart();
      if (address && !order.is_digital) rememberPlace(placeOf(address));
      tellNextPage(`${older ? "older" : "placed"}-${order.id}`);
      router.push(`/${lang}/orders/${order.id}`);
    },
  });

  // What is typed is sent as it is; the API judges it.
  const named = (field: keyof typeof who) => ({ value: who[field], onChange: (event: { target: { value: string } }) => {
    setTyped({ ...who, [field]: event.target.value });
    change();
  } });
  const openForm = (open: boolean) => {
    setAdding(open);
    setSaved(false);
    // An address may be on its way in: nothing is ordered before it is there.
    change();
  };
  const reviewIt = () => {
    // Words in the form for a new address are never passed over: they are
    // saved first, or the browser says what is missing.
    if (!pickUp && form.current && isTyped(form.current)) return form.current.requestSubmit();
    setAdding(null);
    bringAlong();
    look();
  };

  const ready = pickUp || checkoutReady({ cart, addressId, zone, readForZone: cartZone });
  const stage = checkoutStage({ ready, failed: cartFailed, cartRead: cart !== null, digital, addressId, zone });
  const signedOut = cartFailed === "not_authenticated";
  const area = (a: Address) => (lang === "am" ? a.area_name_am : a.area_name_en);
  const byTransport = Object.values(methods).includes("transport");
  const noCash = digital || byTransport;
  const paidIn = (method: Payment) => paymentLabels(t, method, Object.values(methods));

  // Nothing to order: said at once, before an address is typed for nothing.
  if (cart?.line_count === 0) return <Emptied tried={tried}>{empty}</Emptied>;

  // It holds something only the cart puts right.
  const stuck = cart !== null && !cart.can_check_out;
  // Right above the button it answers. After a dropped connection its "Try
  // again" does what that button does.
  const notice = problem ? <CheckoutProblem problem={problem} stuck={stuck} retry={review ? place : look} busy={busy} lang={lang} t={t} /> : null;
  const side = !cart ? null : review ? (
    <ReviewLate
      id="step4"
      title={c.step4}
      review={review}
      to={digital ? null : pickUp ? `${who.recipient_name} · ${who.phone}` : address ? (collected ? [address.recipient_name, address.phone] : [address.recipient_name, area(address), address.landmark]).join(" · ") : null}
      payment={paidIn(paidBy(noCash))}
      next={digital ? d.next : c.next}
      busy={busy}
      place={place}
      lang={lang}
      t={t}
    >
      {notice}
    </ReviewLate>
  ) : (
    <SoFar groups={groups} chosen={ready ? methods : {}} digital={digital} collected={collected} lang={lang} t={t} notice={ready || stuck ? notice : null}>
      {stuck ? (
        <CartFirst cart={cart} said={problem !== null && cartChanged(problem.code)} tried={tried} lang={lang} t={t} />
      ) : ready ? (
        <GoOn busy={busy} onClick={reviewIt} className="basis-40 lg:w-full">{busy ? c.reviewing : c.review}</GoOn>
      ) : addressId ? null : (
        <NextNeeded>{c.deliveryNext}</NextNeeded>
      )}
    </SoFar>
  );

  return (
    <CheckoutFrame ready={ready} reviewed={review !== null} first={digital ? "noAddress" : pickUp ? "who" : undefined} collected={ready && collected} t={t} side={side}>
      <CheckoutStep id="step1" title={digital ? d.checkoutStep1 : pickUp ? c.pickUpStep1 : c.step1}>
        {digital ? <p className="text-sm">{d.checkoutNoAddress}</p> : null}
        <HowItComes how={how} t={t} />
        {pickUp ? (
          <>
            <Field name="who" label={c.pickUpName} autoComplete="name" {...named("recipient_name")} />
            <Field name="who-phone" label={c.pickUpPhone} type="tel" inputMode="tel" autoComplete="tel" {...named("phone")} />
          </>
        ) : null}
        {/* What was typed of an address stays while it is not needed. */}
        {digital ? null : (
          <div hidden={pickUp} className="space-y-3">
            {addresses.length ? (
              <fieldset className="space-y-2">
                <legend className="sr-only">{c.step1}</legend>
                {addresses.map((a) => (
                  <label key={a.id} className={CHOICE}>
                    <input
                      type="radio"
                      name="address"
                      className="h-5 w-5 shrink-0"
                      checked={a.id === addressId}
                      onChange={() => {
                        setAddressId(a.id);
                        setSaved(false);
                        change();
                      }}
                    />
                    <span className="min-w-0">
                      <span className="block font-semibold">{a.recipient_name} · {area(a)}</span>
                      <span className="block text-sm text-slate">{a.landmark}</span>
                    </span>
                  </label>
                ))}
              </fieldset>
            ) : null}
            {saved ? <DoneLine words={c.addressSaved} /> : null}
            {adding ? (
              <NewAddress
                lang={lang}
                t={t}
                mine={addresses.some((one) => one.zone_code === mine?.zone) ? null : mine}
                form={form}
                next={`/${lang}/checkout`}
                onSaved={(address) => {
                  setAddresses((list) => [...list, address]);
                  setAddressId(address.id);
                  change();
                  setAdding(null);
                  setSaved(true);
                }}
                onClose={addresses.length ? () => openForm(false) : undefined}
              />
            ) : (
              <button type="button" autoFocus={adding === false} onClick={() => openForm(true)} className={LINK}>
                <Icon d={PLUS} />
                {c.newAddress}
              </button>
            )}
          </div>
        )}
      </CheckoutStep>

      {cart && stage === "choices" ? (
        <>
          <CheckoutStep id="step2" title={pickUp ? c.pickUpStep2 : c.step2}>
            {groups.map((group) => (
              <fieldset key={group.store_slug} className="space-y-2">
                <legend className="font-semibold wrap-anywhere">{group.store_name}</legend>
                <CheckoutItems items={group.items} lang={lang} t={t} />
                {isStopped(group.items) || !group.delivery_options.length ? (
                  <>
                    <p className="text-sm font-semibold text-clay">{isStopped(group.items) ? <StopsDelivery items={group.items} place={address ? area(address) : ""} collectIn={null} lang={lang} t={t.cart} /> : c.noDelivery}</p>
                    <PageLink href={`/${lang}/cart`} className={LINK}>{c.toCart}</PageLink>
                  </>
                ) : null}
                <DeliveryChoices store={group.store_slug} town={lang === "am" ? group.town_name_am : group.town_name_en} options={group.delivery_options} chosen={methods[group.store_slug]} onChoose={(method) => choose(group.store_slug, method as Method)} made={isMade(group)} lang={lang} t={t} />
              </fieldset>
            ))}
          </CheckoutStep>
          <CheckoutStep id="step3" title={c.step3}>
            <PaymentChoices
              methods={noCash ? DIGITAL_PAYMENTS : PAYMENTS}
              names={paidIn}
              chosen={paidBy(noCash)}
              onChoose={(method) => {
                setPayment(method);
                repay();
              }}
            />
            <p className="text-sm text-slate">{digital ? d.payNote : byTransport ? c.transportPay : c.payNote}</p>
          </CheckoutStep>
        </>
      ) : stage === "failed" ? (
        <div className="space-y-2">
          <ProblemNotice code={cartFailed} text={signedOut ? apiErrorText(t, cartFailed) : t.cart.failed} retry={readCart} always={!signedOut} />
          {signedOut ? <SignInAgain lang={lang} t={t} /> : null}
        </div>
      ) : stage === "closed" ? (
        <p role="alert" className="font-semibold text-clay">{c.areaClosed}</p>
      ) : stage === "reading" ? (
        <CheckoutLoading words={t.cart.loading} />
      ) : null}
    </CheckoutFrame>
  );
}
