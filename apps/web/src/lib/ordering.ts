"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";

import { browserApi, errorCode, isConnectionProblem } from "./api/browser";
import type { components } from "./api/schema";
import { cartChanged, chosenAgain, totalsSoFar } from "./checkout-steps";
import type { Locale } from "./i18n";

type Schemas = components["schemas"];
type Cart = Schemas["CartOut"];
type Group = Cart["groups"][number];
type Option = NonNullable<Group["delivery_options"]>[number];
type Quote = Schemas["QuoteOut"];
type Choice = Schemas["DeliveryChoiceIn"];
export type Method = Choice["method"];
export type Problem = { code: string; text: string };
type Answer<Data> = Promise<{ data?: Data; error?: unknown }>;
/** What an order is placed with, besides where it goes and how it is paid. */
export type Made = { deliveries: Choice[]; expected_total_santim: number; idempotency_key: string };
/** A shop's way that was gone when its choices were read again, and the one
 * that stands chosen now. */
export type Gone = { store: string; before: Method; now: Method };

/** The newest of the orders that were never answered, with its key. */
const newest = <Attempt>(lost: ReadonlyMap<string, Attempt>) => [...lost].at(-1);
const getCart = (lang: Locale, zone: string | undefined): Answer<Cart> => browserApi.GET("/api/v1/cart", { params: { query: { lang, zone } } });

/** An order on its way through checkout, for a signed-in buyer and for a guest
 * alike (D-124): the cart, how each shop brings its items, the review and the
 * order itself. The browser never sends a price: it sends what and where, the
 * server prices it, and the order is placed with the total the buyer saw,
 * which the server compares (G.5). */
export function useOrdering<Placed>({ lang, zone, offered, none, price, order, says, done }: {
  lang: Locale;
  /** The sub-city the order goes to, once an address is chosen. */
  zone: string | undefined;
  /** How a shop may bring its items to this buyer. */
  offered: (group: Group) => Option[];
  /** The way of a shop that has none. */
  none: Method;
  price: (deliveries: Choice[], digital: boolean) => Answer<Quote>;
  /** Everything as it is now; the answer sends it, and again the same. */
  order: (made: Made, digital: boolean) => () => Answer<Placed>;
  /** A refusal in words. */
  says: (code: string, gone?: Gone) => Problem;
  done: (placed: Placed) => void;
}) {
  const [cart, setCart] = useState<Cart | null>(null);
  // The zone the cart was read for: its delivery choices are that zone's.
  const [cartZone, setCartZone] = useState<string | undefined>(undefined);
  // The cart (and so the delivery choices) could not be read.
  const [cartFailed, setCartFailed] = useState("");
  // Only what the buyer chose; for every other shop its first way stands.
  const [picked, setPicked] = useState<Record<string, Method>>({});
  // `changed`: it comes to another total than stood there a moment ago.
  const [review, setReview] = useState<{ quote: Quote; key: string; changed: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [placed, setPlaced] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  // The newest reading of the cart, and the newest change to the order: an
  // answer to an older one comes too late.
  const reading = useRef(0);
  const changes = useRef(0);
  // The orders that were sent and never answered, by their keys: one of them
  // may have been placed, or may still be.
  const lost = useRef(new Map<string, () => Answer<Placed>>());
  // The order is there, and the page goes on to it: what was still on its way
  // from before (an empty cart, a price) says nothing any more.
  const over = useRef(false);

  const waysOf = (one: Cart | null) => chosenAgain((one?.groups ?? []).map((group) => ({ store_slug: group.store_slug, delivery_options: offered(group) })), picked, none);
  const methods = waysOf(cart);
  const digital = cart?.is_digital ?? false;
  const deliveries = Object.entries(methods).map(([store_slug, method]) => ({ store_slug, method }));

  // `quiet`: what is on the page stays when it cannot be read.
  async function take({ data, error }: Awaited<Answer<Cart>>, readFor: string | undefined, quiet: boolean): Promise<Cart | null> {
    if (over.current) return null;
    if (!data) {
      if (!quiet) setCartFailed(errorCode(error));
      return null;
    }
    // Emptied by an order whose answer was lost.
    const unanswered = newest(lost.current);
    if (data.line_count === 0 && unanswered) {
      await send(...unanswered);
      return null;
    }
    setCartFailed("");
    setCart(data);
    setCartZone(readFor);
    return data;
  }
  async function read(quiet = false): Promise<Cart | null> {
    const mine = ++reading.current;
    const answer = await getCart(lang, zone);
    // Else another address was chosen meanwhile.
    return mine === reading.current ? take(answer, zone, quiet) : null;
  }

  // Read without an address too: a digital cart (D-115) needs none, and an
  // empty one is said before anything is typed. The delivery choices depend on
  // the address's zone: read again when it changes.
  const taken = useEffectEvent(take);
  useEffect(() => {
    const mine = ++reading.current;
    void getCart(lang, zone).then((answer) => (mine === reading.current ? taken(answer, zone, false) : null));
  }, [lang, zone]);

  // What the API refused, in words. Where the cart or what its shops offer is
  // not what stands here any more, it is read again, and the order reviewed
  // again. Else the review stays, with its idempotency key: trying again after
  // a dropped connection can never place the order twice (G.5, D-100).
  // `asked`: the newest change when the API was asked.
  async function refused(code: string, asked: number): Promise<void> {
    if (over.current) return;
    const unanswered = newest(lost.current);
    if (code === "cart_empty" && unanswered) return send(...unanswered);
    setProblem(says(code));
    if (!cartChanged(code)) return;
    setReview(null);
    // Something else was chosen while the answer was on its way: what stands
    // here was read for that, and the next review reads it again.
    if (asked !== changes.current) return;
    const now = await read();
    const after = waysOf(now);
    const gone = now?.groups.find(({ store_slug: slug }) => methods[slug] && methods[slug] !== after[slug]);
    if (gone && offered(gone).length) setProblem(says(code, { store: gone.store_name, before: methods[gone.store_slug]!, now: after[gone.store_slug]! }));
  }

  // Sends an order, for the first time or again. One whose answer was lost is
  // kept: with the same key the API gives the order it became, if it did. One
  // that is refused was never placed.
  async function send(key: string, attempt: () => Answer<Placed>): Promise<void> {
    const asked = changes.current;
    setBusy(true);
    setProblem(null);
    const { data, error } = await attempt();
    if (over.current) return;
    if (data) {
      over.current = true;
      setPlaced(true);
      return done(data);
    }
    const code = errorCode(error);
    if (isConnectionProblem(code)) lost.current.set(key, attempt);
    else lost.current.delete(key);
    await refused(code, asked);
    setBusy(false);
  }

  async function look(): Promise<void> {
    setBusy(true);
    setProblem(null);
    const asked = changes.current;
    const before = cart && totalsSoFar(cart.groups, methods).total;
    // The cart again too: what a shop has changed since it was read is said
    // now, in the button's place, not after "Place order".
    const [now, { data, error }] = await Promise.all([read(true), price(deliveries, digital)]);
    if (asked === changes.current && !over.current) {
      if (!data) await refused(errorCode(error), asked);
      else if (now?.can_check_out !== false) setReview({ quote: data, key: crypto.randomUUID().replaceAll("-", ""), changed: data.grand_total_santim !== before });
    }
    setBusy(false);
  }
  async function place(): Promise<void> {
    if (review) await send(review.key, order({ deliveries, expected_total_santim: review.quote.grand_total_santim, idempotency_key: review.key }, digital));
  }
  /** Something of the order was changed: it is reviewed again. */
  function change() {
    changes.current += 1;
    setReview(null);
    setProblem(null);
  }

  return {
    cart, cartZone, cartFailed, digital, methods, review, problem,
    busy: busy || placed,
    readCart: () => void read(),
    look: () => void look(),
    place: () => void place(),
    change,
    choose: (store: string, method: Method) => {
      setPicked((ways) => ({ ...ways, [store]: method }));
      change();
    },
    setProblem,
  };
}
