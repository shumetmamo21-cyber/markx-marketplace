"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";

import { browserApi, errorCode, isConnectionProblem } from "./api/browser";
import type { Confirm } from "@/components/ConfirmNumber";

import type { components } from "./api/schema";
import { cartChanged, chosenAgain, NOT_SERVED, notLookedFor, totalsSoFar } from "./checkout-steps";
import type { Locale } from "./i18n";

type Schemas = components["schemas"];
type Cart = Schemas["CartOut"];
type Group = Cart["groups"][number];
type Option = NonNullable<Group["delivery_options"]>[number];
type Quote = Schemas["QuoteOut"];
type Choice = Schemas["DeliveryChoiceIn"];
export type Method = Choice["method"];
export type Problem = { code: string; text: string; way?: { href: string; words: string }; confirm?: Confirm | null };
type Answer<Data> = Promise<{ data?: Data; error?: unknown }>;
type Ways = Record<string, Method>;
/** An order as it was sent, and is sent again. `facts`: all the buyer gave for it. */
type Sent<Placed> = { facts: string; send: () => Answer<Placed> };
/** What an order is placed with, besides where it goes and how it is paid. */
export type Made = { deliveries: Choice[]; expected_total_santim: number; idempotency_key: string; read: Schemas["ReadDeliveryIn"][] };
/** A shop's way that was gone when its choices were read again, and the one
 * that stands chosen now. */
export type Gone = { store: string; before: Method; now: Method };

/** The one way of everything that is picked up (D-187). */
const COLLECTED = [{ method: "shop_collection", fee_santim: 0 }] as Option[];
/** Whether all of it can be picked up at its shops, wherever the buyer is. */
const canCollect = (cart: Cart | null) => !!cart?.groups.every((group) => group.can_collect);

/** The newest of the orders that were never answered, with its key. */
const newest = <Order>(lost: ReadonlyMap<string, Order>) => [...lost].at(-1);
type Refusal = { error?: { details?: { words?: string[]; link?: string; link_words?: string; confirm?: Confirm | null } } } | undefined;
const choices = (ways: Ways): Choice[] => Object.entries(ways).map(([store_slug, method]) => ({ store_slug, method }));
const allOf = (given: string, pickUp: boolean, ways: Ways) => JSON.stringify([given, pickUp, Object.entries(ways).sort()]);
const getCart = (lang: Locale, zone: string | undefined): Answer<Cart> => browserApi.GET("/api/v1/cart", { params: { query: { lang, zone } } });

/** An order on its way through checkout, for a signed-in buyer and for a guest
 * alike (D-124): the cart, how each shop brings its items, the review and the
 * order itself. The browser never sends a price: it sends what and where, the
 * server prices it, and the order is placed with the total the buyer saw,
 * which the server compares (G.5). */
export function useOrdering<Placed>({ lang, zone: chosen, collects = true, given, session, offered, none, price, order, says, done }: {
  lang: Locale;
  /** The sub-city the order goes to, once an address is chosen. */
  zone: string | undefined;
  /** Whether this buyer may pick everything up, where all of it can be (D-187). */
  collects?: boolean;
  /** What the buyer gives here, in one text: where it goes and how it is paid. */
  given: string;
  /** Asks whether the buyer is still signed in; none for a guest. */
  session?: () => Answer<unknown>;
  /** How a shop may bring its items to this buyer. */
  offered: (group: Group) => Option[];
  /** The way of a shop that has none. */
  none: Method;
  price: (deliveries: Choice[], digital: boolean, pickUp: boolean) => Answer<Quote>;
  /** Everything as it is now; the answer sends it, and again the same. */
  order: (made: Made, digital: boolean, pickUp: boolean) => () => Answer<Placed>;
  /** A refusal in words. */
  says: (code: string, pickUp: boolean, gone?: Gone) => Problem;
  /** `older`: it is the order as it was sent before something was changed
   * here, and that change is not in it. */
  done: (placed: Placed, older: boolean) => void;
}) {
  const [cart, setCart] = useState<Cart | null>(null);
  // The zone the cart was read for: its delivery choices are that zone's.
  const [cartZone, setCartZone] = useState<string | undefined>(undefined);
  // The cart (and so the delivery choices) could not be read for a zone.
  const [failed, setFailed] = useState<{ code: string; zone: string | undefined } | null>(null);
  // To be picked up, all of it (D-187): so it is, as long as all of it can be.
  const [wish, setWish] = useState(false);
  // Only what the buyer chose or has reviewed; for every other shop its first
  // way stands.
  const [picked, setPicked] = useState<Ways>({});
  // The server's price of the order, with the `ways` it was asked for: those
  // it is placed with. `changed`: it comes to another total than stood there a
  // moment ago.
  const [review, setReview] = useState<{ quote: Quote; key: string; changed: boolean; ways: Ways; digital: boolean; pickUp: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  // One of the two buttons was used: what has taken its place says so.
  const [tried, setTried] = useState(false);
  const [placed, setPlaced] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  // The newest reading of the cart, and the newest change to the order: an
  // answer to an older one comes too late.
  const reading = useRef(0);
  const changes = useRef(0);
  // The orders that were sent and never answered, by their keys: one of them
  // may have been placed, or may still be.
  const lost = useRef(new Map<string, Sent<Placed>>());
  // The order is there, and the page goes on to it: what was still on its way
  // from before (an empty cart, a price) says nothing any more.
  const over = useRef(false);

  const all = collects && canCollect(cart);
  const pickUp = wish && all;
  // Nothing goes anywhere: no place is asked for, and none is asked about.
  const zone = pickUp ? undefined : chosen;
  /** Each shop's part, with the ways that this buyer has. */
  const partsOf = (one: Cart | null) => (one?.groups ?? []).map((group) => ({ ...group, delivery_options: pickUp ? COLLECTED : offered(group) }));
  const groups = partsOf(cart);
  const waysOf = (one: Cart | null, wanted: Ways) => chosenAgain(partsOf(one), wanted, none);
  const methods = waysOf(cart, picked);
  const digital = cart?.is_digital ?? false;
  // All that stands here now, to tell it from what an order was sent with.
  const facts = allOf(given, pickUp, review?.ways ?? methods);
  const latest = useRef(facts);
  useEffect(() => {
    latest.current = facts;
  });

  // The cart that was read, or null when there is none to go on with: what
  // there is to say about that is said. `reviewing`: right above the button,
  // and what is on the page stays.
  async function take({ data, error }: Awaited<Answer<Cart>>, readFor: string | undefined, reviewing: boolean): Promise<Cart | null> {
    if (over.current) return null;
    let code = data ? "" : errorCode(error);
    if (data?.line_count === 0) {
      // Emptied by an order whose answer was lost.
      const unanswered = newest(lost.current);
      if (unanswered) {
        await send(...unanswered);
        return null;
      }
      // Or a visitor's: the buyer is not signed in any more.
      const answer = await session?.();
      if (answer?.error) code = errorCode(answer.error);
    }
    if (!data || code) {
      // The zone was switched off since the page was opened.
      if (code === "zone_not_found") code = NOT_SERVED;
      if (reviewing) setProblem(says(code, pickUp));
      else setFailed({ code, zone: readFor });
      return null;
    }
    setFailed(null);
    setCart(data);
    setCartZone(readFor);
    return data;
  }
  async function read(): Promise<Cart | null> {
    const mine = ++reading.current;
    const answer = await getCart(lang, zone);
    // Else another address was chosen meanwhile.
    return mine === reading.current ? take(answer, zone, false) : null;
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
  // `asked`: the newest change when the API was asked, and the `ways` it was
  // asked for.
  async function refused(error: unknown, asked: number, ways: Ways): Promise<void> {
    const code = errorCode(error);
    if (over.current) return;
    const unanswered = newest(lost.current);
    if (code === "cart_empty" && unanswered) return send(...unanswered);
    // Of the limits the API says itself what is true for this person, and the way to the open order (D-183).
    const { words, link, link_words, confirm } = (error as Refusal)?.error?.details ?? {};
    setProblem({ ...says(code, pickUp), confirm, ...(words ? { text: words.join(" ") } : {}), ...(link && link_words ? { way: { href: `/${lang}${link}`, words: link_words } } : {}) });
    if (!cartChanged(code)) return;
    setReview(null);
    // Something else was chosen while the answer was on its way: what stands
    // here was read for that, and the next review reads it again.
    if (asked !== changes.current) return;
    const now = await read();
    // It cannot all be picked up any more: the page asks for the place, and says why.
    if (pickUp && now && !canCollect(now)) return setProblem(null);
    const after = waysOf(now, ways);
    const gone = now?.groups.find(({ store_slug: slug }) => ways[slug] && ways[slug] !== after[slug]);
    if (gone && offered(gone).length) setProblem(says(code, pickUp, { store: gone.store_name, before: ways[gone.store_slug]!, now: after[gone.store_slug]! }));
  }

  // Sends an order, for the first time or again. One whose answer was lost is
  // kept: with the same key the API gives the order it became, if it did. One
  // that is refused was never placed, unless the API did not even look for it.
  async function send(key: string, sent: Sent<Placed>, ways = methods): Promise<void> {
    const asked = changes.current;
    setBusy(true);
    setTried(true);
    setProblem(null);
    const { data, error } = await sent.send();
    if (over.current) return;
    if (data) {
      over.current = true;
      setPlaced(true);
      return done(data, sent.facts !== latest.current);
    }
    const code = errorCode(error);
    if (isConnectionProblem(code)) {
      lost.current.set(key, sent);
      // Another way to pay was chosen while it was on its way.
      if (sent.facts !== latest.current) setReview(null);
    } else if (!notLookedFor(code)) lost.current.delete(key);
    await refused(error, asked, ways);
    setBusy(false);
  }

  async function look(): Promise<void> {
    setBusy(true);
    setTried(true);
    setProblem(null);
    // What stands there is what is reviewed, also if a shop offers another
    // way before it by now.
    setPicked((before) => ({ ...before, ...methods }));
    const asked = changes.current;
    const before = cart && totalsSoFar(groups, methods).total;
    reading.current += 1;
    // The cart again too: what a shop has changed since it was read is said
    // now, in the button's place, not after "Place order".
    const [answer, { data, error }] = await Promise.all([getCart(lang, zone), price(choices(methods), digital, pickUp)]);
    if (asked === changes.current && !over.current) {
      const code = data ? "" : errorCode(error);
      // Not signed in any more: the cart that came is a visitor's.
      if (code === "not_authenticated") setProblem(says(code, pickUp));
      else {
        const now = await take(answer, zone, true);
        if (now && !data) await refused(error, asked, methods);
        else if (now?.can_check_out && data) setReview({ quote: data, key: crypto.randomUUID().replaceAll("-", ""), changed: data.grand_total_santim !== before, ways: methods, digital, pickUp });
      }
    }
    setBusy(false);
  }
  async function place(): Promise<void> {
    if (!review) return;
    const { key, quote, ways } = review;
    // With what the buyer read of each delivery: a shop may change its price or its days in this
    // minute, and nobody orders at what they did not read (D-180).
    const read = quote.groups.map((group) => ({ store_slug: group.store_slug, fee_santim: group.delivery_fee_santim, promised_hours: group.promised_hours }));
    // Inside Telegram: its own question comes with the first order, whose news it is about (D-202).
    await window.markxTg?.mayWrite("order", setBusy);
    const made = { deliveries: choices(ways), expected_total_santim: quote.grand_total_santim, idempotency_key: key, read };
    await send(key, { facts, send: order(made, review.digital, review.pickUp) }, ways);
  }
  /** Something of the order was changed: it is reviewed again. */
  function change() {
    changes.current += 1;
    setReview(null);
    setProblem(null);
  }

  return {
    cart, cartZone, digital, groups, methods, review, problem, tried,
    /** Everything is picked up, and how the buyer says so. `gone`: it was, and cannot be any more. */
    pickUp,
    how: {
      all, pickUp,
      gone: wish && !!cart && !all && !digital,
      // Each shop's first way stands again.
      choose: (one: boolean) => {
        setWish(one);
        setPicked({});
        change();
      },
    },
    /** Nothing of it is brought, as it stands chosen now. */
    collected: groups.length > 0 && Object.values(methods).every((method) => method === "shop_collection"),
    cartFailed: failed && failed.zone === zone ? failed.code : "",
    busy: busy || placed,
    readCart: () => void read(),
    look: () => void look(),
    place: () => void place(),
    change,
    /** Another way to pay: the sums stay, and the review with them. Not once
     * an order was sent and never answered: it may be placed as it was. */
    repay: () => (lost.current.size ? change() : setProblem(null)),
    choose: (store: string, method: Method) => {
      setPicked((ways) => ({ ...ways, [store]: method }));
      change();
    },
    setProblem,
  };
}
