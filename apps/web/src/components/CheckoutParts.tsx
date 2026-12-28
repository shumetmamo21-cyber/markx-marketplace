"use client";

import { type ReactNode, useEffect, useRef } from "react";

import { useStill } from "@/lib/acting";
import type { components } from "@/lib/api/schema";
import { type CartWords, itemNeeds } from "@/lib/cart-words";
import { checkoutSteps, totalsSoFar, wayOut } from "@/lib/checkout-steps";
import { howLong } from "@/lib/how-long";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { deliveryLabel } from "@/lib/labels";
import { noticeReady } from "@/lib/order-notice";
import { formatPrice } from "@/lib/price";
import { BUTTON, BUTTON_QUIET, CARD, CHOICE, HEADING } from "@/lib/ui";

import { AmountLine, WithAmount } from "./AmountLine";
import { MadeToOrderLine } from "./MadeToOrder";
import { Note } from "./Note";
import { OpeningLate } from "./OpeningLate";
import { OrderNotice } from "./OrderNotice";
import { PageLink } from "./PageLink";
import { ProductThumb } from "./ProductThumb";
import { ProblemNotice } from "./Resilience";
import { ShopWords } from "./ShopWords";
import { Steps } from "./Steps";

// What checkout looks like, for a signed-in buyer and for a guest alike
// (D-124): the four steps on top, a card for each, and one summary that says
// what the order comes to, beside the steps on a wide screen.

type Schemas = components["schemas"];
type Cart = Schemas["CartOut"];
type Group = Cart["groups"][number];
type Quote = Schemas["QuoteOut"];
export type CheckoutText = Pick<Messages, "checkout" | "steps" | "opening" | "time"> & CartWords;

/** The page: the steps, and beside them (`side`) the total so far, then the
 * review. On a phone the one stands under the other. */
export function CheckoutFrame({ ready, reviewed, digital = false, t, side, children }: { ready: boolean; reviewed: boolean; digital?: boolean; t: CheckoutText; side: ReactNode; children: ReactNode }) {
  return (
    // `data-checkout`: the way through checkout has no other ways beside it, so
    // a phone's bottom bar is not there. A second tap on a button that has just
    // gone would else leave the page, and with it all that was typed.
    <div className="space-y-4" data-checkout="">
      <Steps
        of="checkout"
        label={t.steps.checkout}
        done={t.steps.done}
        // Nothing is carried for a digital item: no address is asked for (D-115).
        steps={checkoutSteps({ ready, reviewed }).map((step) => ({ ...step, name: t.steps[step.id === "address" && digital ? "noAddress" : step.id] }))}
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)] lg:items-start">
        <div className="space-y-4">{children}</div>
        {side}
      </div>
    </div>
  );
}

/** One step's card. */
export function CheckoutStep({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className={`${CARD} space-y-3 p-4`} aria-labelledby={id}>
      <h2 id={id} className={HEADING}>{title}</h2>
      {children}
    </section>
  );
}

/** The shape of the steps that wait for the cart. */
export function CheckoutLoading({ words }: { words: string }) {
  return (
    <>
      <p role="status" className="sr-only">{words}</p>
      <div aria-hidden="true" className="space-y-4">
        <div className="skeleton h-44" />
        <div className="skeleton h-36" />
      </div>
    </>
  );
}

/** What is asked of the shop where an item is made to order (D-114). */
function MadeNote({ item, t }: { item: { made_to_order_days?: number | null; note?: string | null }; t: CheckoutText }) {
  return <MadeToOrderLine days={item.made_to_order_days} note={item.note} words={{ madeToOrder: t.cart.madeToOrder, note: `${t.cart.note}: {note}` }} />;
}

/** What is being bought from one store, each with its photo (D-113), at the
 * delivery step of checkout, signed in or as a guest: with what is asked of
 * the shop where it is made to order (D-114), and what the cart has to answer
 * first. */
export function CheckoutItems({ items, lang, t }: { items: Group["items"]; lang: Locale; t: CheckoutText }) {
  return (
    <ul className="space-y-2" data-checkout-items="">
      {items.map((item) => (
        <li key={item.offer_id} className="flex flex-wrap items-center gap-3">
          <ProductThumb url={item.thumb_url} size={48} />
          <span className="min-w-0 flex-1 basis-32 text-sm">
            <span className="font-semibold"><ShopWords page={lang}>{item.product_name}</ShopWords></span>
            {item.variant_label ? <span className="text-slate"> · {item.variant_label}</span> : null}
            <span className="text-slate"> × {item.quantity}</span>
            <MadeNote item={item} t={t} />
            {itemNeeds(t, item, lang).map((words) => <span key={words} className="block font-semibold text-clay">{words}</span>)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Whether a shop makes something of its part first (D-114). */
export function isMade(group: { items: readonly { made_to_order_days?: number | null }[] }): boolean {
  return group.items.some((item) => item.made_to_order_days != null);
}

type Option = { method: string; fee_santim: number; promised_hours?: number | null };

/** How one store can bring its items, with the time and the fee of each. The
 * hours are those from the shop to the door: beside an item that is made
 * first (`made`, D-114) they would promise too much. `town`: where the shop
 * stands, for whoever fetches the goods there. */
export function DeliveryChoices({ store, town, options, chosen, onChoose, made = false, lang, t }: { store: string; town: string; options: readonly Option[]; chosen: string | undefined; onChoose: (method: string) => void; made?: boolean; lang: Locale; t: CheckoutText }) {
  const c = t.checkout;
  return options.map((option) => (
    <label key={option.method} className={CHOICE}>
      <input type="radio" name={`delivery-${store}`} className="h-5 w-5 shrink-0" checked={chosen === option.method} onChange={() => onChoose(option.method)} />
      <WithAmount amount={option.method === "digital" ? null : formatPrice(option.fee_santim, lang)}>
        {deliveryLabel(t, option.method)}
        {option.method === "shop_collection" ? <span className="block text-sm text-slate">{town}</span> : null}
        {option.promised_hours && !made ? <span className="block text-sm text-slate">{fill(c.hours, { time: howLong(option.promised_hours, t) })}</span> : null}
      </WithAmount>
    </label>
  ));
}

/** `names`: how each way to pay is called here. */
export function PaymentChoices<Method extends string>({ methods, names, chosen, onChoose }: { methods: readonly Method[]; names: (method: Method) => string; chosen: Method; onChoose: (method: Method) => void }) {
  return (
    <div className="@container">
      {/* Two and two where their names fit beside each other. */}
      <div className="grid gap-2 @min-[18rem]:grid-cols-2">
        {methods.map((value) => (
          <label key={value} className={CHOICE}>
            <input type="radio" name="payment" className="h-5 w-5 shrink-0" checked={chosen === value} onChange={() => onChoose(value)} />
            <span className="min-w-0">{names(value)}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

/** What the order comes to so far, with the delivery chosen, and the way on
 * (`children`). As in the cart, the sum and the way on stay at the bottom of
 * a phone's screen (`.buy-bar`), with what went wrong (`notice`) above them;
 * on a wide screen they end the card. The server prices it all again at the
 * review. */
export function SoFar({ groups, chosen, digital, lang, t, notice, children }: { groups: readonly Group[]; chosen: Readonly<Record<string, string>>; digital: boolean; lang: Locale; t: CheckoutText; notice?: ReactNode; children?: ReactNode }) {
  const { items, delivery, total } = totalsSoFar(groups, chosen);
  const c = t.checkout;
  return (
    <div className={`${CARD} space-y-2 p-4 lg:sticky lg:top-24`} data-so-far="">
      <h2 className={HEADING}>{c.summary}</h2>
      <AmountLine label={t.cart.itemsTotal} amount={formatPrice(items, lang)} />
      {digital || delivery === null ? null : <AmountLine label={c.delivery} amount={formatPrice(delivery, lang)} />}
      {total === null ? null : <AmountLine label={c.total} amount={formatPrice(total, lang)} sum="whole" />}
      <div className="buy-bar flex flex-wrap items-center justify-between gap-x-4 gap-y-2 lg:block lg:space-y-3 lg:pt-2">
        {notice ? <div className="w-full">{notice}</div> : null}
        <p className="lg:hidden">
          <span className="block text-sm">{total === null ? t.cart.itemsTotal : c.total}</span>
          <span className="price block whitespace-nowrap text-lg">{formatPrice(total ?? items, lang)}</span>
        </p>
        {children}
      </div>
    </div>
  );
}

/** What went wrong, right above the button it answers, with the way to where
 * it is put right when that is not here. The button was switched off while it
 * worked, and may be gone with its review: someone who goes by keyboard or by
 * ear goes on from here. */
export function CheckoutProblem({ problem, stuck, retry, busy, lang, t }: { problem: { code: string; text: string }; stuck: boolean; retry: () => void; busy: boolean; lang: Locale; t: CheckoutText }) {
  // While the cart is stuck, the way there stands in the button's place.
  const way = stuck && wayOut(problem.code) === "cart" ? null : wayOut(problem.code);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!document.activeElement || document.activeElement === document.body) box.current?.focus({ preventScroll: true });
  }, [problem]);
  return (
    <div ref={box} tabIndex={-1} className="space-y-2" data-checkout-problem="">
      <ProblemNotice code={problem.code} text={problem.text} retry={retry} busy={busy} />
      {way === "cart" ? <PageLink href={`/${lang}/cart`} className={BUTTON_QUIET}>{t.checkout.toCart}</PageLink> : null}
      {way === "sign_in" ? <SignInAgain lang={lang} t={t} /> : null}
    </div>
  );
}

/** The way back in, for a buyer who is not signed in any more. */
export function SignInAgain({ lang, t }: { lang: Locale; t: CheckoutText }) {
  return <PageLink href={`/${lang}/sign-in?next=/${lang}/checkout`} className={BUTTON_QUIET}>{t.checkout.signIn}</PageLink>;
}

/** Takes the place of the keyboard and of a screen reader when the button they
 * were on has gone (`tried`: it was used) and nothing else has taken it. */
function useTaking<Part extends HTMLElement>(tried: boolean) {
  const part = useRef<Part>(null);
  useEffect(() => {
    if (tried && (!document.activeElement || document.activeElement === document.body)) part.current?.focus({ preventScroll: true });
  }, [tried]);
  return part;
}

/** What the page says while nothing is in the cart: read out when that is what
 * came of a button. */
export function Emptied({ tried, children }: { tried: boolean; children: ReactNode }) {
  const part = useTaking<HTMLDivElement>(tried);
  return <div ref={part} tabIndex={-1} role={tried ? "status" : undefined}>{children}</div>;
}

/** Something in the cart only the cart puts right (a new price to accept, an
 * item that is gone): what it is and the way there, in the place of the
 * review, before anything is filled in for nothing. `said`: a refusal stands
 * above it. */
export function CartFirst({ cart, said, tried = false, lang, t }: { cart: Cart; said: boolean; tried?: boolean; lang: Locale; t: CheckoutText }) {
  const part = useTaking<HTMLParagraphElement>(tried);
  const [first] = cart.groups.flatMap((group) => group.items).flatMap((item) => itemNeeds(t, item, lang).map((words) => <><ShopWords page={lang}>{item.product_name}</ShopWords>: {words}</>));
  const words = first ?? (said ? null : t.cart.answerFirst);
  return (
    <>
      {words ? <p ref={part} tabIndex={-1} role="alert" className="min-w-0 flex-1 basis-40 text-sm font-semibold wrap-anywhere text-clay">{words}</p> : null}
      <PageLink href={`/${lang}/cart`} className={`${BUTTON} basis-40 lg:w-full`}>{t.checkout.toCart}</PageLink>
    </>
  );
}

/** What is asked for before the delivery is known, where the button will be. */
export function NextNeeded({ children }: { children: ReactNode }) {
  return <p className="min-w-0 flex-1 basis-40 text-sm text-slate">{children}</p>;
}

/** The heading of what has taken the place of something else on the page: the
 * reader is taken to it, and it stands at the top of the screen. */
export function NextHeading({ id, as: Heading = "h2", children }: { id: string; as?: "h1" | "h2"; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start" });
  }, []);
  return <Heading id={id} ref={heading} tabIndex={-1} className={HEADING}>{children}</Heading>;
}

/** The button that leads on, in the look of its place. */
export function GoOn({ busy, onClick, className, children }: { busy: boolean; onClick: () => void; className: string; children?: ReactNode }) {
  const still = useStill();
  return <button type="button" disabled={busy || !still} onClick={onClick} className={`${BUTTON} ${className}`}>{children}</button>;
}

/** The last step, in the place of the total so far: where the order goes and
 * how it is paid, what comes from each shop, how, and what it comes to, all of
 * it as the server priced it; then (`children`) what to read before ordering,
 * and the button with the sum on it. */
export function ReviewStep({ id, title, review: { quote, changed }, to, payment, next, busy, place, lang, t, children }: {
  id: string;
  title: string;
  review: { quote: Quote; changed: boolean };
  to: string | null;
  payment: string;
  next: string;
  busy: boolean;
  place: () => void;
  lang: Locale;
  t: CheckoutText;
  children?: ReactNode;
}) {
  const c = t.checkout;
  return (
    <Note tone="ask" as="section" className="space-y-3" aria-labelledby={id}>
      <NextHeading id={id}>{title}</NextHeading>
      {changed ? <p role="alert" className="font-semibold text-clay">{c.newTotal}</p> : null}
      <div className="space-y-1 text-sm">
        {to ? <p className="wrap-anywhere"><span className="text-slate">{t.steps.address}: </span>{to}</p> : null}
        <p><span className="text-slate">{t.steps.payment}: </span>{payment}</p>
        {quote.cash_possible || quote.is_digital ? null : <p>{c.transportPay}</p>}
      </div>
      {quote.groups.map((group) => (
        <div key={group.store_slug} className="space-y-1 border-t border-line pt-3">
          <p className="font-semibold">{group.store_name}</p>
          <OpeningLate opening={group.opening} lang={lang} t={t.opening} />
          <ul className="text-sm">
            {group.items.map((item) => (
              <li key={item.offer_id} className="wrap-anywhere">
                {item.quantity} × <ShopWords page={lang}>{item.product_name}</ShopWords>{item.variant_label ? ` · ${item.variant_label}` : ""}
                <MadeNote item={item} t={t} />
              </li>
            ))}
          </ul>
          <AmountLine label={t.cart.itemsTotal} amount={formatPrice(group.items_total_santim, lang)} />
          {quote.is_digital ? null : <AmountLine label={`${c.delivery} · ${deliveryLabel(t, group.delivery_method)}`} amount={formatPrice(group.delivery_fee_santim, lang)} />}
          {group.promised_hours && !isMade(group) ? <p className="text-sm">{group.to_other_town ? `${fill(c.fromTown, { town: lang === "am" ? group.town_name_am : group.town_name_en })} ` : ""}{fill(c.hours, { time: howLong(group.promised_hours, t) })}</p> : null}
          {quote.groups.length > 1 ? <AmountLine label={c.total} amount={formatPrice(group.total_santim, lang)} sum="part" /> : null}
          <p className="text-sm text-slate">{fill(c.seller, { legal: group.seller_legal_name, address: group.shop_address })}</p>
          {group.return_policy ? <p className="text-sm text-slate">{fill(c.returns, { policy: group.return_policy })}</p> : null}
        </div>
      ))}
      <AmountLine label={c.grandTotal} amount={formatPrice(quote.grand_total_santim, lang)} sum="whole" />
      <p className="text-sm text-slate">{next}</p>
      <OrderNotice notice={quote.notice} id={`${id}-notice`} />
      {children}
      <GoOn busy={busy || !noticeReady(quote.notice)} onClick={place} className="w-full text-lg">
        {busy ? c.placing : `${c.place} · ${formatPrice(quote.grand_total_santim, lang)}`}
      </GoOn>
    </Note>
  );
}
