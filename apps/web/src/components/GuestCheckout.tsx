"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { recountCart } from "@/lib/cart-count";
import { cartChanged, type DigitalWords, NOT_SERVED, refusalWords } from "@/lib/checkout-steps";
import { checkoutReady } from "@/lib/digital";
import { type GuestForm, guestDeliveryOptions, guestDetails, guestErrorText, orderLink, trackPageHref } from "@/lib/guest-checkout";
import { forgetKey, keepKey, KEPT_MINUTES, keptKey } from "@/lib/guest-order";
import { type ErrorTexts, fill, type Locale, type Messages } from "@/lib/i18n";
import { CHECK } from "@/lib/icons";
import { paymentLabels } from "@/lib/labels";
import { type Method, useOrdering } from "@/lib/ordering";
import { looksLikeMobile, refusedNumber } from "@/lib/phone";
import { formatPrice } from "@/lib/price";
import { BUTTON, BUTTON_QUIET, FIELD, HEADING } from "@/lib/ui";
import type { ZoneChoice } from "@/lib/zones";

import { CartFirst, CheckoutFrame, CheckoutItems, CheckoutLoading, CheckoutProblem, CheckoutStep, DeliveryChoices, Emptied, GoOn, isMade, NextHeading, NextNeeded, PaymentChoices, ReviewStep, SoFar } from "./CheckoutParts";
import { DoneLine } from "./DoneLine";
import { Icon } from "./Icon";
import { Note } from "./Note";
import { PageLink } from "./PageLink";
import { backToThePlace, PlaceNow } from "./PlaceNow";
import { ProblemNotice } from "./Resilience";
import { GUEST_CHECKOUT_ACTION, TurnstileWidget } from "./TurnstileWidget";

type Schemas = components["schemas"];
type Terms = Schemas["GuestCheckoutTermsOut"];
type Payment = Schemas["GuestCheckoutIn"]["payment_method"];

const PAYMENTS: Payment[] = ["cash", "telebirr", "bank_transfer", "ethqr"];
const EMPTY: GuestForm = { recipient: "", phone: "", area: "", landmark: "", notes: "" };

type Keep = typeof import("./KeepOrder").KeepOrder;
type PlacedWords = ErrorTexts & Pick<Messages, "guest" | "checkout" | "keep">;

/** `sent`: what it was placed with, where that is not what was typed last. */
type Placed = { code: string; href: string; sent: string | null };
const placedOrder = (order: Schemas["GuestOrderOut"], lang: Locale, sent: string | null): Placed => ({ code: order.order_code, href: trackPageHref(order.tracking_path, lang) ?? "", sent });

/** The order is placed: its code, its link, and "Keep your order" (D-167), which is loaded only now;
 * where that does not come, the link stays. It is here again when the page is loaded again, for a while, unless
 * the guest takes it away (D-128). */
function PlacedOrder({ placed, empty, lang, t }: { placed: Placed; empty: ReactNode; lang: Locale; t: PlacedWords }) {
  const g = t.guest;
  const [Keep, setKeep] = useState<{ Order: Keep } | null>(null);
  useEffect(() => {
    void import("./KeepOrder").then((it) => setKeep({ Order: it.KeepOrder }), () => {});
  }, []);
  const [copied, setCopied] = useState(false);
  const [removed, setRemoved] = useState(false);
  if (removed) {
    return (
      <>
        <DoneLine words={g.removed} />
        {empty}
      </>
    );
  }
  const link = placed.href && typeof window !== "undefined" ? new URL(placed.href, window.location.origin).toString() : placed.href;
  return (
    <Note tone="ask" as="section" className="mx-auto max-w-2xl space-y-4" aria-labelledby="guest-placed">
      <div className="flex flex-wrap items-center gap-3">
        <span aria-hidden="true" className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-highland text-white">
          <Icon d={CHECK} className="h-7 w-7" />
        </span>
        {/* The link below is all there is: the reader is taken here. */}
        <div className="min-w-0 flex-1 basis-40 wrap-anywhere">
          <NextHeading id="guest-placed" as="h1">{fill(g.placed, { code: placed.code })}</NextHeading>
        </div>
      </div>
      {placed.sent ? (
        // Its answer was lost, and something was changed before it came back.
        <Note tone="problem" role="alert" className="space-y-1" data-as-first-sent="">
          <p className="font-semibold text-clay">{g.asFirstSent}</p>
          <p className="text-sm wrap-anywhere">{placed.sent}</p>
        </Note>
      ) : null}
      <p role="status" className="font-semibold text-highland">{g.saveLink}</p>
      <Note className="break-all text-sm" data-guest-link="">{link}</Note>
      <div className="flex flex-wrap gap-3">
        <a href={placed.href} className={BUTTON}>{g.openOrder}</a>
        <button
          type="button"
          className={BUTTON_QUIET}
          onClick={() => {
            void navigator.clipboard?.writeText(link).then(() => setCopied(true), () => setCopied(false));
          }}
        >
          {g.copyLink}
        </button>
      </div>
      {copied ? <p role="status" className="text-sm font-semibold text-highland">{g.copied}</p> : null}
      {Keep ? <Keep.Order link={orderLink(placed.href, placed.code)} lang={lang} t={t} /> : null}
      <p className="text-sm text-slate">{t.checkout.next}</p>
      <div className="space-y-2 border-t border-line pt-3">
        <p className="text-sm">{fill(g.keptHere, { minutes: KEPT_MINUTES })}</p>
        <button
          type="button"
          className={BUTTON_QUIET}
          onClick={() => {
            forgetKey();
            setRemoved(true);
          }}
        >
          {g.removeLink}
        </button>
      </div>
    </Note>
  );
}

/** Nothing is in the cart. That is also so after an order was placed in this
 * tab: the page was loaded again, or the answer was lost with the connection.
 * MarkX is asked for its link (D-128); without one it is `children`. */
function PlacedBefore({ lang, empty, t, children }: { lang: Locale; empty: ReactNode; t: PlacedWords & Pick<Messages, "cart">; children: ReactNode }) {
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
  if ("order" in answer) return <PlacedOrder placed={answer.order} empty={empty} lang={lang} t={t} />;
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
// `intro`: the page's heading, until the order is placed. `empty`: what the
// page says while nothing is in the cart.
export function GuestCheckout({ lang, t, zones, terms, intro, empty, siteKey, lite = false }: {
  lang: Locale;
  t: ErrorTexts & Pick<Messages, "guest" | "checkout" | "cart" | "steps" | "opening" | "place" | "keep"> & { digital: DigitalWords<"guest"> };
  zones: ZoneChoice[];
  terms: Terms;
  intro: ReactNode;
  empty: ReactNode;
  siteKey?: string;
  lite?: boolean;
}) {
  const g = t.guest;
  const c = t.checkout;
  const [form, setForm] = useState<GuestForm>(EMPTY);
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

  const place = zones.flatMap((z) => z.areas.map((a) => ({ zone: z.code, id: a.id, name: lang === "am" ? a.name_am : a.name_en }))).find((a) => a.id === form.area);
  const ways = (group: { delivery_options: Schemas["CartOut"]["groups"][number]["delivery_options"] }) => guestDeliveryOptions(group.delivery_options, terms.shop_collection);
  const { cart, cartZone, cartFailed, methods, review, problem, tried, busy, readCart, look, place: send, change, choose, repay, setProblem } = useOrdering<Schemas["GuestOrderOut"] & { sent: string }>({
    lang,
    zone: place?.zone,
    given: JSON.stringify([guestDetails(form), payment]),
    offered: ways,
    none: "seller_rider",
    price: (deliveries) => browserApi.POST("/api/v1/checkout/guest/quote", { params: { query: { lang } }, body: { guest: guestDetails(form), deliveries } }),
    order: (made) => {
      const guest = guestDetails(form);
      const body = { ...made, guest, payment_method: payment };
      const paid = paymentLabels(t, payment, made.deliveries.map(({ method }) => method));
      const sent = [guest.recipient_name, guest.phone, place?.name, guest.landmark, guest.driver_notes, paid].filter(Boolean).join(" · ");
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
    says: (answer, gone) => {
      const code = refusedNumber(answer, form.phone);
      // The one answer the API can only read, not guess: the way back to it.
      if (code === "phone_invalid") phone.current?.focus();
      return { code, text: refusalWords(t, code, gone, guestErrorText(t, code)) };
    },
    done: (order, older) => {
      void recountCart();
      setPlaced(placedOrder(order, lang, older ? order.sent : null));
    },
  });

  const edit = (field: Exclude<keyof GuestForm, "place">) => (event: { target: { value: string } }) => {
    const value = event.target.value;
    // Another part of the town is not where the point is.
    if (field === "area" && form.area && asking) {
      setAsking(false);
      setRound((n) => n + 1);
    }
    setForm((current) => ({ ...current, [field]: value, ...(field === "area" && current.area ? { place: null } : {}) }));
    change();
  };
  // While the phone looks for the place nothing goes on without it, and nothing is taken back later.
  const lookOnce = () => (asking ? backToThePlace(document) : look());
  const order = () => (siteKey && !token.current ? setProblem({ code: "bot_check", text: g.botCheck }) : send());

  if (placed) return <PlacedOrder placed={placed} empty={empty} lang={lang} t={t} />;

  if (cart?.line_count === 0) {
    return (
      <PlacedBefore lang={lang} empty={empty} t={t}>
        {intro}
        <Emptied tried={tried}>{empty}</Emptied>
      </PlacedBefore>
    );
  }

  if (cart?.is_digital) {
    return (
      <>
        {intro}
        <Note tone="problem" as="section" role="alert" className="mx-auto max-w-2xl space-y-3" aria-labelledby="guest-digital">
          <h2 id="guest-digital" className={HEADING}>{t.digital.guestTitle}</h2>
          <p>{t.digital.guestLead}</p>
          <PageLink href={`/${lang}/sign-in?next=/${lang}/checkout`} className={BUTTON}>{t.digital.signIn}</PageLink>
        </Note>
      </>
    );
  }

  const area = form.area;
  const ready = checkoutReady({ cart, addressId: area, zone: place?.zone, readForZone: cartZone });
  // Done once every answer it needs is there; the API judges them (G.5).
  const addressed = ready && looksLikeMobile(form.phone) && [form.recipient, form.landmark].every((answer) => answer.trim() !== "");

  // MarkX has switched off the area's sub-city since the page was opened.
  const closed = cartFailed === NOT_SERVED;
  const comes = Object.values(methods).some((method) => method !== "shop_collection");
  const paidIn = (method: Payment) => paymentLabels(t, method, Object.values(methods));

  // It holds something only the cart puts right.
  const stuck = cart !== null && !cart.can_check_out;
  // Right above the button it answers. After a dropped connection its "Try
  // again" does what that button does.
  const notice = problem ? <CheckoutProblem problem={problem} stuck={stuck} retry={review ? order : lookOnce} busy={busy} lang={lang} t={t} /> : null;
  const side = !cart ? null : review ? (
    <ReviewStep
      id="guest-step4"
      title={g.step4}
      review={review}
      to={comes ? [form.recipient.trim(), place?.name, form.landmark.trim()].filter(Boolean).join(" · ") : null}
      payment={paidIn(payment)}
      next={c.next}
      busy={busy}
      place={order}
      lang={lang}
      t={t}
    >
      {siteKey ? (
        <TurnstileWidget
          siteKey={siteKey}
          resetKey={botReset}
          action={GUEST_CHECKOUT_ACTION}
          onToken={(value) => {
            token.current = value;
            // What was asked for is there.
            if (value) setProblem((now) => (now?.code === "bot_check" ? null : now));
          }}
        />
      ) : null}
      {notice}
    </ReviewStep>
  ) : (
    <SoFar groups={cart.groups} chosen={ready ? methods : {}} digital={false} lang={lang} t={t} notice={ready || stuck ? notice : null}>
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
      {intro}
      <CheckoutFrame ready={addressed} reviewed={review !== null} t={t} side={side}>
        <CheckoutStep id="guest-step1" title={g.step1}>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{g.name}</span>
            <input name="recipient" autoComplete="name" required value={form.recipient} onChange={edit("recipient")} className={FIELD} />
          </label>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{g.phone}</span>
            <input ref={phone} name="phone" type="tel" inputMode="tel" autoComplete="tel" required value={form.phone} onChange={edit("phone")} aria-describedby="guest-phone-hint" className={FIELD} />
            <span id="guest-phone-hint" className="block text-sm text-slate">{g.phoneHint}</span>
          </label>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{c.area}</span>
            <select name="area" required value={area} onChange={edit("area")} className={FIELD}>
              <option value="" disabled>{c.chooseArea}</option>
              {zones.map((zone) => (
                <optgroup key={zone.code} label={lang === "am" ? zone.name_am : zone.name_en}>
                  {zone.areas.filter((a) => a.is_active !== false).map((a) => (
                    <option key={a.id} value={a.id}>{lang === "am" ? a.name_am : a.name_en}</option>
                  ))}
                </optgroup>
              ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{c.landmark}</span>
            <input name="landmark" required minLength={3} value={form.landmark} onChange={edit("landmark")} className={FIELD} />
          </label>
          <PlaceNow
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
          <label className="block space-y-1">
            <span className="block text-sm font-semibold">{c.notes}</span>
            <input name="notes" value={form.notes} onChange={edit("notes")} className={FIELD} />
          </label>
          <p className="text-sm text-slate">{g.noAccount}</p>
        </CheckoutStep>

        {cart && ready ? (
          <>
            <CheckoutStep id="guest-step2" title={g.step2}>
              {!terms.shop_collection ? <p className="text-sm text-slate">{g.doorOnly}</p> : null}
              {cart.groups.map((group) => {
                const options = ways(group);
                return (
                  <fieldset key={group.store_slug} className="space-y-2">
                    <legend className="font-semibold wrap-anywhere">{group.store_name}</legend>
                    <CheckoutItems items={group.items} lite={lite} lang={lang} t={t} />
                    {options.length ? null : <p className="text-sm text-clay">{g.noDoorDelivery}</p>}
                    <DeliveryChoices store={group.store_slug} options={options} chosen={methods[group.store_slug]} onChoose={(method) => choose(group.store_slug, method as Method)} made={isMade(group)} lang={lang} t={t} />
                  </fieldset>
                );
              })}
            </CheckoutStep>
            <CheckoutStep id="guest-step3" title={g.step3}>
              <PaymentChoices
                methods={PAYMENTS}
                names={paidIn}
                chosen={payment}
                onChoose={(method) => {
                  setPayment(method);
                  repay();
                }}
              />
              <p className="text-sm text-slate">{c.payNote}</p>
              <p className="text-sm text-slate">{fill(g.limit, { amount: formatPrice(terms.max_order_value_santim, lang) })}</p>
            </CheckoutStep>
          </>
        ) : cartFailed ? (
          <div className="space-y-2">
            <ProblemNotice code={cartFailed} text={closed ? guestErrorText(t, cartFailed) : t.cart.failed} retry={readCart} always={!closed} />
          </div>
        ) : area ? (
          <CheckoutLoading words={t.cart.loading} />
        ) : null}
      </CheckoutFrame>
    </>
  );
}
