// Where one shop's part of an order is, as a line of steps (D-124). The API
// decides every status (blueprint G.6); this only says which steps a part
// passes, for how it reaches the buyer, and which one it stands at.

export type StepState = "done" | "now" | "next";

export type OrderStepId = "ordered" | "confirmed" | "packed" | "on_the_way" | "received" | "ready_to_collect" | "collected" | "paid_and_yours" | "failed" | "problem";

export type OrderStep = { id: OrderStepId; state: StepState; at: string | null };

type Part = { status: string; delivery_method: string; events: readonly { to_status: string; occurred_at: string }[] };

/** The status that reaches each step. */
const DELIVERY: readonly [OrderStepId, string][] = [
  ["ordered", "placed"],
  ["confirmed", "confirmed"],
  ["packed", "ready"],
  ["on_the_way", "out_for_delivery"],
  // Never named "Delivered": that word is a status, and stands on the page
  // only once it is true.
  ["received", "delivered"],
];
const COLLECTION: readonly [OrderStepId, string][] = [
  ["ordered", "placed"],
  ["confirmed", "confirmed"],
  ["ready_to_collect", "ready"],
  ["collected", "delivered"],
];
// A digital item (D-115): the shop's recorded payment releases it at once.
const DIGITAL: readonly [OrderStepId, string][] = [
  ["ordered", "placed"],
  ["confirmed", "confirmed"],
  ["paid_and_yours", "delivered"],
];

/** Where a status stands on the line, when it is not a step itself. */
const STANDS_AT: Record<string, string> = {
  paid: "confirmed",
  completed: "delivered",
};
/** The rider came back: in the place of "on the way", until the shop sends it
 * again or takes it back. */
const FAILED: [OrderStepId, string] = ["failed", "delivery_failed"];
/** Handed over, says the shop; the buyer reported a problem, perhaps that
 * nothing came: the way ends there until MarkX has decided. */
const PROBLEM: [OrderStepId, string] = ["problem", "disputed"];

/** Ended without the buyer keeping the goods: words say so, not a line. */
export const ENDED = ["declined", "expired", "cancelled", "returned", "refunded"] as const;

/** Whether a sale came to nothing: the shop receives nothing for it. */
export function isLost(status: string): boolean {
  return (ENDED as readonly string[]).includes(status);
}

/** The steps of a part, or null when it ended another way (or its status is
 * one this page does not know, which its words then say). */
export function orderSteps(part: Part): OrderStep[] | null {
  const way = part.delivery_method === "digital" ? DIGITAL : part.delivery_method === "shop_collection" ? COLLECTION : DELIVERY;
  const line = part.status === "disputed" ? [...way.slice(0, -1), PROBLEM] : part.status === "delivery_failed" ? way.map((step) => (step[0] === "on_the_way" ? FAILED : step)) : way;
  const status = STANDS_AT[part.status] ?? part.status;
  const here = line.findIndex(([, reached]) => reached === status);
  if (here < 0) return null;
  const last = line.length - 1;
  return line.map(([id, reached], index) => ({
    id,
    // The last step is the end of the way: nothing is waited for any more.
    state: index < here || (here === last && id !== "problem") ? "done" : index === here ? "now" : "next",
    // The newest time it was reached: a rider may be sent twice.
    at: index <= here ? (part.events.filter((event) => event.to_status === reached).at(-1)?.occurred_at ?? null) : null,
  }));
}

/** What a whole order says of itself. The API calls it completed as soon as
 * nothing is on its way any more and something was handed over (D-038). While
 * a problem with one shop's part is open, or the buyer has not said yet that
 * its goods are right, the order still waits for them, among those to receive
 * (P-124-1): it says what that part says. */
export function orderStatus(order: { status: string; seller_orders: readonly { status: string }[] }): string {
  if (order.status !== "completed") return order.status;
  return ["disputed", "delivered"].find((open) => order.seller_orders.some((part) => part.status === open)) ?? order.status;
}

/** How a whole order reaches its buyer, when every shop's part does so the
 * same way: goods that were all collected are not "delivered". */
export function orderWay(order: { seller_orders: readonly { delivery_method: string }[] }): string | undefined {
  const [first, ...others] = new Set(order.seller_orders.map((part) => part.delivery_method));
  return others.length ? undefined : first;
}

/** Whether an order is over: nobody waits for anything any more, neither the
 * goods nor the buyer's word on them. */
export function isOver(order: { seller_orders: readonly { status: string }[] }): boolean {
  return order.seller_orders.every((part) => part.status === "completed" || isLost(part.status));
}

/** Whether goods of an order are still to be handed over, and looked at first. */
export function awaitsGoods(order: { seller_orders: readonly { status: string; delivery_method: string }[] }): boolean {
  return order.seller_orders.some((part) => part.delivery_method !== "digital" && !["delivered", "completed", "disputed", ...ENDED].includes(part.status));
}

/** How a status looks: waiting for somebody, moving, well ended, ended
 * without a sale, or in trouble. Its words always stand on it. */
export type StatusTone = "waiting" | "moving" | "good" | "ended" | "problem";

const TONES: Record<string, StatusTone> = {
  placed: "waiting",
  awaiting_seller: "waiting",
  confirmed: "moving",
  paid: "moving",
  ready: "moving",
  out_for_delivery: "moving",
  in_progress: "moving",
  partly_delivered: "moving",
  delivered: "good",
  completed: "good",
  delivery_failed: "problem",
  disputed: "problem",
};

export function statusTone(status: string): StatusTone {
  return TONES[status] ?? "ended";
}
