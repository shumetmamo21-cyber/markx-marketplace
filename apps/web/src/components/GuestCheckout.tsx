"use client";

import { type ComponentProps, type ReactNode, useEffect, useRef, useState } from "react";

import { browserApi, errorCode, isConnectionProblem, NETWORK_FAILED } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { recountCart } from "@/lib/cart-count";
import { cartChanged, type DigitalWords, NOT_SERVED, refusalWords } from "@/lib/checkout-steps";
import { checkoutReady, DIGITAL_PAYMENTS } from "@/lib/digital-checkout";
import { type GuestForm, guestDeliveryOptions, guestDetails, guestErrorText, trackPageHref } from "@/lib/guest-checkout";
import { forgetKey, keepKey, keptKey } from "@/lib/guest-order";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { paymentLabels } from "@/lib/labels";
import type { CartAtCheckout, StepsOfCheckout } from "@/lib/order-words";
import { type Method, useOrdering } from "@/lib/ordering";
import { type MyPlace, placeName, rememberPlace } from "@/lib/my-place";
import { looksLikeMobile, refusedNumber } from "@/lib/phone";
import type { FinderWords } from "@/lib/place-words";
import { formatPrice } from "@/lib/price";
import { BUTTON, HEADING, LINK } from "@/lib/ui";

import { CartFirst, CheckoutFrame, CheckoutItems, CheckoutLoading, CheckoutProblem, CheckoutStep, DeliveryChoices, Emptied, Field, GoOn, HowItComes, isMade, NextNeeded, PaymentChoices, ReviewLate, SoFar } from "./CheckoutParts";
import { Note } from "./Note";
import { PageLink } from "./PageLink";
import { PlaceField } from "./PlaceField";
import { backToThePlace, PlaceLate } from "./PlaceLate";
import type { Placed, PlacedOrder, PlacedWords } from "./PlacedOrder";
import { ProblemNotice } from "./Resilience";
import { isStopped, StopsDelivery } from "./StopsDelivery";
import type { TurnstileWidget } from "./TurnstileWidget";
import { bringAlong, useLater } from "./useLater";

type Schemas = components["schemas"];
type Terms = Schemas["GuestCheckoutTermsOut"];
type Payment = Schemas["GuestCheckoutIn"]["payment_method"];

const PAYMENTS: Payment[] = ["cash", ...DIGITAL_PAYMENTS];
const EMPTY: GuestForm = { recipient: "", phone: "", area: "", landmark: "", notes: "" };

const placedOrder = (order: Schemas["GuestOrderOut"], lang: Locale, sent: string | null): Placed => ({ code: order.order_code, href: trackPageHref(order.tracking_path, lang) ?? "", sent });

/** `PlacedOrder` has come with the last step, before anybody can order: only a page that is loaded again
 * has to fetch it. Where that does not come, the way to the order stands there all the same. */
function PlacedLate(props: ComponentProps<typeof PlacedOrder>) {
  const { later, failed, bring } = useLater(true);
  if (later) return <later.PlacedOrder {...props} />;
  if (!failed) return <CheckoutLoading words={props.t.checkout.reviewing} />;
  return (
    <>
      <ProblemNotice code={NETWORK_FAILED} retry={() => void bring()} itself />
      <a href={props.placed.href} className={BUTTON}>{props.t.guest.openOrder}</a>
    </>
  );
}

/** "Are you a person?" stands only at the review, and comes then. */
function BotCheck(props: Omit<ComponentProps<typeof TurnstileWidget>, "action">) {
  const { later, failed, bring } = useLater(true);
  if (later) return <later.TurnstileWidget {...props} action={later.GUEST_CHECKOUT_ACTION} />;
  return failed ? <ProblemNotice code={NETWORK_FAILED} retry={() => void bring()} itself /> : null;
}

/** Nothing is in the cart. That is also so after an order was placed in this
 * tab: the page was loaded again, or the answer was lost with the connection.
 * MarkX is asked for its link (D-128); without one it is `children`. */
function PlacedBefore({ lang, empty, t, children }: { lang: Locale; empty: ReactNode; t: PlacedWords & { cart: Pick<Messages["cart"], "loading"> }; children: ReactNode }) {
  const [key] = useState(keptKey);
  const [answer, setAnswer] = useState<{ order: Placed } | { code: string } | null>(null);
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (!key) return;
    let here = true;
    void browserApi.POST("/api/v1/checkout/guest/again", { body: { idempotency_key: key } }).then(({ data, error }) => {
      const code = data ? "" : errorCode(error);
      // Never placed, or too long ago.
      if (!data && !isConnectionProblem(code)) forgetKey();
      if (here) setAnswer(data ? { order: placedOrder(data, lang, null) } : { code });
    });
    return () => {
      here = false;
    };
  }, [key, asked, lang]);
  if (!key) return children;
  if (!answer) return <CheckoutLoading words={t.cart.loading} />;
  if ("order" in answer) return <PlacedLate placed={answer.order} empty={empty} lang={lang} t={t} />;
  return (
    <>
      {isConnectionProblem(answer.code) ? (
        <ProblemNotice
          code={answer.code}
          retry={() => {
            setAnswer(null);
            setAsked((n) => n + 1);
          }}
        />
      ) : null}
      {children}
    </>
  );
}

// Guest checkout (C-07, D-108): the same four short steps as the signed-in
// checkout, with what the order comes to beside them (D-124), and the same
// `useOrdering` behind them. The guest types a name, a delivery address and a
// phone number; the API prices everything, checks every limit and the bot
// check, and answers with the order's code and its secure tracking link, which
// the guest may then keep (`KeepOrder.tsx`, D-167). Nothing is saved in the browser but the cart MarkX
// already keeps and, in this tab, the key of the last order (`guest-order.ts`).
// `intro`: the page's heading, and `more`: what stands below its first sentence, until the order is placed. `empty`: what the
// page says while nothing is in the cart. `mine`: where the guest said that
// goods should go (D-180).
export function GuestCheckout({ lang, t, mine, terms, intro, more, empty, siteKey }: {
  lang: Locale;
  t: PlacedWords & Pick<Messages, "opening" | "place" | "time"> & { cart: CartAtCheckout; steps: StepsOfCheckout; town: FinderWords; digital: DigitalWords<"guest"> };
  mine: MyPlace | null;
  terms: Terms;
  intro: ReactNode;
  more: ReactNode;
  empty: ReactNode;
  siteKey?: string;
}) {
  const g = t.guest;
  const c = t.checkout;
  const [form, setForm] = useState<GuestForm>(EMPTY);
  const [where, setWhere] = useState<MyPlace | null>(mine);
  const [payment, setPayment] = useState<Payment>("cash");
  // The bot check's one-time token. Read from the ref when sending, so a
  // "try again" never sends a token an earlier attempt used up.
  const token = useRef<string | null>(null);
  const phone = useRef<HTMLInputElement>(null);
  const [asking, setAsking] = useState(false);
  // Each change of the area while the phone was looking: its answer is nothing for the new one.
  const [round, setRound] = useState(0);
  const [botReset, setBotReset] = useState(0);
  const [placed, setPlaced] = useState<Placed | null>(null);

  const goingTo = where ? placeName(where, lang) : "";
  // What a bus brings is not paid in cash (D-180).
  const paidBy = (ways: readonly string[]): Payment => (payment === "cash" && ways.includes("transport") ? "telebirr" : payment);
  const details = (picked: boolean) => guestDetails({ ...form, area: where?.area ?? "", town: where?.typed ? where.en : undefined }, picked);
  const { cart, cartZone, cartFailed, groups, methods, how, pickUp, collected, review, problem, tried, busy, readCart, look, place: send, change, choose, repay, setProblem } = useOrdering<Schemas["GuestOrderOut"] & { sent: string }>({
    lang,
    zone: where?.zone,
    collects: terms.shop_collection,
    given: JSON.stringify([details(false), payment]),
    offered: (group) => guestDeliveryOptions(group.delivery_options, terms.shop_collection),
    none: terms.shop_collection ? "shop_collection" : "seller_rider",
    price: (deliveries, _, picked) => browserApi.POST("/api/v1/checkout/guest/quote", { params: { query: { lang } }, body: { guest: details(picked), deliveries } }),
    order: (made, _, picked) => {
      const guest = details(picked);
      const by = paidBy(made.deliveries.map(({ method }) => method));
      const body = { ...made, guest, payment_method: by };
      const paid = paymentLabels(t, by, made.deliveries.map(({ method }) => method));
      const sent = [guest.recipient_name, guest.phone, ...(picked ? [c.pickUp] : [goingTo, form.landmark.trim(), form.notes.trim()]), paid].filter(Boolean).join(" · ");
      return async () => {
        keepKey(made.idempotency_key);
        const { data, error } = await browserApi.POST("/api/v1/checkout/guest", { params: { query: { lang } }, body: { ...body, ...(token.current ? { bot_token: token.current } : {}) } });
        // A token is good once: ask for a fresh one whatever the answer.
        if (siteKey) {
          token.current = null;
          setBotReset((n) => n + 1);
        }
        return { data: data && { ...data, sent }, error };
      };
    },
    says: (answer, _, gone) => {
      const code = refusedNumber(answer, form.phone);
      // The one answer the API can only read, not guess: the way back to it.
      if (code === "phone_invalid") phone.current?.focus();
      return { code, text: refusalWords(t, code, gone, guestErrorText(t, code)) };
    },
    done: (order, older) => {
      void recountCart();
      if (where) rememberPlace(where);
      setPlaced(placedOrder(order, lang, older ? order.sent : null));
    },
  });

  const edit = (field: Exclude<keyof GuestForm, "place">) => (event: { target: { value: string } }) => {
    const value = event.target.value;
    setForm((current) => ({ ...current, [field]: value }));
    change();
  };
  const goesTo = (chosen: MyPlace | null) => {
    // Another part of the town is not where the point is.
    if (where && asking) {
      setAsking(false);
      setRound((n) => n + 1);
    }
    if (where) setForm((current) => ({ ...current, place: null }));
    setWhere(chosen);
    change();
  };
  // While the phone looks for the place nothing goes on without it, and nothing is taken back later.
  const lookOnce = () => {
    if (asking && !pickUp) return backToThePlace(document);
    bringAlong();
    look();
  };
  const order = () => (siteKey && !token.current ? setProblem({ code: "bot_check", text: g.botCheck }) : send());

  // Whoever picks everything up gives no address (D-187), and the first sentence says so.
  const head = (lead: string) => (
    <header className="space-y-2">
      {intro}
      <p className="text-slate">{lead}</p>
      {more}
    </header>
  );

  if (placed) return <PlacedLate placed={placed} empty={empty} lang={lang} t={t} />;

  if (cart?.line_count === 0) {
    return (
      <PlacedBefore lang={lang} empty={empty} t={t}>
        {head(g.lead)}
        <Emptied tried={tried}>{empty}</Emptied>
      </PlacedBefore>
    );
  }

  if (cart?.is_digital) {
    return (
      <>
        {head(g.lead)}
        <Note tone="problem" as="section" role="alert" className="mx-auto max-w-2xl space-y-3" aria-labelledby="guest-digital">
          <h2 id="guest-digital" className={HEADING}>{t.digital.guestTitle}</h2>
          <p>{t.digital.guestLead}</p>
          <PageLink href={`/${lang}/sign-in?next=/${lang}/checkout`} className={BUTTON}>{t.digital.signIn}</PageLink>
        </Note>
      </>
    );
  }

  const area = where?.area ?? "";
  const ready = pickUp || checkoutReady({ cart, addressId: area, zone: where?.zone, readForZone: cartZone });
  // Done once every answer it needs is there; the API judges them (G.5).
  const addressed = ready && looksLikeMobile(form.phone) && [form.recipient, pickUp ? "-" : form.landmark].every((answer) => answer.trim() !== "");

  // MarkX has switched off the area's sub-city since the page was opened.
  const closed = cartFailed === NOT_SERVED;
  const byTransport = Object.values(methods).includes("transport");
  const paidIn = (method: Payment) => paymentLabels(t, method, Object.values(methods));

  // It holds something only the cart puts right.
  const stuck = cart !== null && !cart.can_check_out;
  // Right above the button it answers. After a dropped connection its "Try
  // again" does what that button does.
  const notice = problem ? <CheckoutProblem problem={problem} stuck={stuck} retry={review ? order : lookOnce} busy={busy} lang={lang} t={t} /> : null;
  const side = !cart ? null : review ? (
    <ReviewLate
      id="guest-step4"
      title={g.step4}
      review={review}
      to={[form.recipient.trim(), ...(collected ? [form.phone.trim()] : [goingTo, form.landmark.trim()])].filter(Boolean).join(" · ")}
      payment={paidIn(paidBy(Object.values(methods)))}
      next={c.next}
      busy={busy}
      place={order}
      lang={lang}
      t={t}
    >
      {siteKey ? (
        <BotCheck
          siteKey={siteKey}
          resetKey={botReset}
          onToken={(value) => {
            token.current = value;
            // What was asked for is there.
            if (value) setProblem((now) => (now?.code === "bot_check" ? null : now));
          }}
        />
      ) : null}
      {notice}
    </ReviewLate>
  ) : (
    <SoFar groups={groups} chosen={ready ? methods : {}} digital={false} collected={collected} lang={lang} t={t} notice={ready || stuck ? notice : null}>
      {stuck ? (
        <CartFirst cart={cart} said={problem !== null && cartChanged(problem.code)} tried={tried} lang={lang} t={t} />
      ) : ready ? (
        <GoOn busy={busy} onClick={lookOnce} className="basis-40 lg:w-full">{busy ? c.reviewing : c.review}</GoOn>
      ) : area ? null : (
        <NextNeeded>{g.chooseAreaFirst}</NextNeeded>
      )}
    </SoFar>
  );

  return (
    <>
      {head(pickUp ? g.pickUpLead : g.lead)}
      <CheckoutFrame ready={addressed} reviewed={review !== null} first={pickUp ? "who" : "address"} collected={ready && collected} t={t} side={side}>
        <CheckoutStep id="guest-step1" title={pickUp ? c.pickUpStep1 : g.step1}>
          <HowItComes how={how} t={t} />
          <Field name="recipient" label={g.name} autoComplete="name" required value={form.recipient} onChange={edit("recipient")} />
          <Field ref={phone} name="phone" label={pickUp ? c.pickUpPhone : g.phone} hint={g.phoneHint} type="tel" inputMode="tel" autoComplete="tel" required value={form.phone} onChange={edit("phone")} />
          {/* What was typed of a place stays while it is not needed. */}
          <div hidden={pickUp} className="space-y-3">
          <Field name="phone2" label={c.phone2} hint={c.phone2Hint} type="tel" inputMode="tel" autoComplete="off" value={form.phone2 ?? ""} onChange={edit("phone2")} />
          <PlaceField lang={lang} t={t} value={where} label={c.area} onChange={goesTo} />
          <Field name="landmark" label={c.landmark} required minLength={3} value={form.landmark} onChange={edit("landmark")} />
          <PlaceLate
            key={round}
            words={t.place}
            place={form.place ?? null}
            onPlace={(place) => {
              setForm((current) => ({ ...current, place }));
              change();
            }}
            onAsking={(now) => {
              setAsking(now);
              if (now) change();
            }}
          />
          <Field name="notes" label={c.notes} value={form.notes} onChange={edit("notes")} />
          </div>
          <p className="text-sm text-slate">{g.noAccount}</p>
        </CheckoutStep>

        {cart && ready ? (
          <>
            <CheckoutStep id="guest-step2" title={pickUp ? c.pickUpStep2 : g.step2}>
              {!terms.shop_collection ? <p className="text-sm text-slate">{g.doorOnly}</p> : null}
              {groups.map((group) => {
                const options = group.delivery_options;
                return (
                  <fieldset key={group.store_slug} className="space-y-2">
                    <legend className="font-semibold wrap-anywhere">{group.store_name}</legend>
                    <CheckoutItems items={group.items} lang={lang} t={t} />
                    {isStopped(group.items) ? (
                      <>
                        <p className="text-sm font-semibold text-clay"><StopsDelivery items={group.items} place={goingTo} collectIn={null} lang={lang} t={t.cart} /></p>
                        <PageLink href={`/${lang}/cart`} className={LINK}>{c.toCart}</PageLink>
                      </>
                    ) : options.length ? null : <p className="text-sm text-clay">{fill(terms.shop_collection ? g.noDoorDelivery : g.noDoorSignIn, { place: goingTo, town: lang === "am" ? group.town_name_am : group.town_name_en })}</p>}
                    <DeliveryChoices store={group.store_slug} town={lang === "am" ? group.town_name_am : group.town_name_en} options={options} chosen={methods[group.store_slug]} onChoose={(method) => choose(group.store_slug, method as Method)} made={isMade(group)} lang={lang} t={t} />
                  </fieldset>
                );
              })}
            </CheckoutStep>
            <CheckoutStep id="guest-step3" title={g.step3}>
              <PaymentChoices
                methods={byTransport ? DIGITAL_PAYMENTS : PAYMENTS}
                names={paidIn}
                chosen={paidBy(Object.values(methods))}
                onChoose={(method) => {
                  setPayment(method);
                  repay();
                }}
              />
              <p className="text-sm text-slate">{byTransport ? c.transportPay : c.payNote}</p>
              <p className="text-sm text-slate">{fill(g.limit, { amount: formatPrice(terms.max_order_value_santim, lang) })}</p>
            </CheckoutStep>
          </>
        ) : cartFailed ? (
          <div className="space-y-2">
            <ProblemNotice code={cartFailed} text={closed ? guestErrorText(t, cartFailed) : t.cart.failed} retry={readCart} always={!closed} itself />
          </div>
        ) : area ? (
          <CheckoutLoading words={t.cart.loading} />
        ) : null}
      </CheckoutFrame>
    </>
  );
}
