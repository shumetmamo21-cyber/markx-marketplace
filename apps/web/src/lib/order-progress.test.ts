import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import en from "../../messages/en.json";
import { awaitsGoods, ENDED, isOver, orderStatus, orderSteps, orderWay, statusTone } from "./order-progress";

// D-124: where one shop's part of an order is, as a line of steps.

const event = (to_status: string, hour: number) => ({ to_status, occurred_at: `2026-12-20T${String(hour).padStart(2, "0")}:00:00Z` });
const states = (status: string, delivery_method = "seller_rider", events: ReturnType<typeof event>[] = []) =>
  orderSteps({ status, delivery_method, events })?.map((step) => `${step.id}:${step.state}`);

// The API's own list of statuses, so that a new one cannot be forgotten here.
const MODELS = readFileSync(fileURLToPath(new URL("../../../api/markx/orders/models.py", import.meta.url)), "utf8");
const API_STATUSES = [...(/class SellerOrderStatus\(StrEnum\):\n((?: {4}\w+ = "\w+"\n)+)/.exec(MODELS)?.[1] ?? "").matchAll(/"(\w+)"/g)].map((m) => m[1] ?? "");

describe("the steps of an order", () => {
  it("goes from ordered to delivered with a rider", () => {
    expect(states("placed")).toEqual(["ordered:now", "confirmed:next", "packed:next", "on_the_way:next", "received:next"]);
    expect(states("confirmed")).toEqual(["ordered:done", "confirmed:now", "packed:next", "on_the_way:next", "received:next"]);
    expect(states("ready")).toEqual(["ordered:done", "confirmed:done", "packed:now", "on_the_way:next", "received:next"]);
    expect(states("out_for_delivery")).toEqual(["ordered:done", "confirmed:done", "packed:done", "on_the_way:now", "received:next"]);
    expect(states("delivered")).toEqual(["ordered:done", "confirmed:done", "packed:done", "on_the_way:done", "received:done"]);
    expect(states("completed")).toEqual(states("delivered"));
    expect(states("out_for_delivery", "partner_courier")).toEqual(states("out_for_delivery"));
  });

  it("has no way to go for what is collected at the shop, and only a payment for a digital item", () => {
    expect(states("ready", "shop_collection")).toEqual(["ordered:done", "confirmed:done", "ready_to_collect:now", "collected:next"]);
    expect(states("completed", "shop_collection")).toEqual(["ordered:done", "confirmed:done", "ready_to_collect:done", "collected:done"]);
    expect(states("confirmed", "digital")).toEqual(["ordered:done", "confirmed:now", "paid_and_yours:next"]);
    expect(states("delivered", "digital")).toEqual(["ordered:done", "confirmed:done", "paid_and_yours:done"]);
  });

  it("says in the place of the way that a delivery failed, until the shop sends it again or takes it back", () => {
    expect(states("delivery_failed")).toEqual(["ordered:done", "confirmed:done", "packed:done", "failed:now", "received:next"]);
    const events = [event("placed", 8), event("out_for_delivery", 11), event("delivery_failed", 12)];
    expect(orderSteps({ status: "delivery_failed", delivery_method: "seller_rider", events })?.map((step) => step.at?.slice(11, 13) ?? null)).toEqual(["08", null, null, "12", null]);
    expect(states("out_for_delivery")?.join()).not.toContain("failed");
    expect(states("paid")).toEqual(states("confirmed"));
  });

  it("stands at the problem while one is open, and never says then that the goods were received", () => {
    expect(states("disputed")).toEqual(["ordered:done", "confirmed:done", "packed:done", "on_the_way:done", "problem:now"]);
    expect(states("disputed", "shop_collection")).toEqual(["ordered:done", "confirmed:done", "ready_to_collect:done", "problem:now"]);
    expect(states("disputed", "digital")).toEqual(["ordered:done", "confirmed:done", "problem:now"]);
    const events = [event("placed", 8), event("out_for_delivery", 11), event("delivered", 12), event("disputed", 14)];
    expect(orderSteps({ status: "disputed", delivery_method: "seller_rider", events })?.at(-1)?.at).toBe("2026-12-20T14:00:00Z");
    // Decided for the shop: received after all.
    expect(states("completed")?.at(-1)).toBe("received:done");
  });

  it("draws no line for a part that ended another way, or for a status it does not know", () => {
    for (const status of [...ENDED, "constructor", "something_new"]) expect(states(status), status).toBeUndefined();
  });

  it("knows every status the API has, with words and a look for each", () => {
    expect(API_STATUSES.length).toBe(14);
    for (const status of API_STATUSES) {
      const ended = (ENDED as readonly string[]).includes(status);
      expect(states(status) === undefined, status).toBe(ended);
      expect(statusTone(status) === "ended", status).toBe(ended);
      expect(en.status, status).toHaveProperty(status);
    }
    for (const status of ["awaiting_seller", "in_progress", "partly_delivered"]) expect(statusTone(status), status).not.toBe("ended");
  });

  it("never names a step with the words of a status that is not reached yet", () => {
    const lines = ["seller_rider", "shop_collection", "digital"].flatMap((method) => orderSteps({ status: "placed", delivery_method: method, events: [] }) ?? []);
    const names: Record<string, string> = en.steps;
    for (const step of lines.filter((one) => one.state === "next")) {
      for (const status of [en.status.delivered, en.status.completed, en.status.paid]) expect(names[step.id], step.id).not.toBe(status);
    }
  });

  it("calls a whole order completed only once nothing in it waits for the buyer any more", () => {
    const whole = (status: string, ...parts: string[]) => orderStatus({ status, seller_orders: parts.map((part) => ({ status: part })) });
    for (const ended of ["completed", ...ENDED]) {
      expect(whole("completed", "completed", ended), ended).toBe("completed");
      expect(whole("completed", ended, "delivered"), ended).toBe("delivered");
      expect(whole("completed", "disputed", ended), ended).toBe("disputed");
    }
    // A problem comes before goods that only wait for the buyer's word.
    expect(whole("completed", "delivered", "disputed", "completed")).toBe("disputed");
    // Any other word of the API's stands.
    for (const other of ["awaiting_seller", "partly_delivered", "in_progress", "cancelled"]) expect(whole(other, "delivered", "disputed", "placed"), other).toBe(other);
  });

  it("calls an order over once every part is completed or came to nothing, and not a moment before", () => {
    const over = (...parts: string[]) => isOver({ seller_orders: parts.map((status) => ({ status })) });
    for (const status of API_STATUSES) {
      const done = ["completed", ...ENDED].includes(status);
      expect(over(status), status).toBe(done);
      expect(over("completed", status), status).toBe(done);
    }
  });

  it("says how a whole order reaches its buyer only where every shop's part does so the same way", () => {
    const way = (...parts: string[]) => orderWay({ seller_orders: parts.map((delivery_method) => ({ delivery_method })) });
    expect(way("shop_collection")).toBe("shop_collection");
    expect(way("shop_collection", "shop_collection")).toBe("shop_collection");
    expect(way("shop_collection", "seller_rider")).toBeUndefined();
    expect(way()).toBeUndefined();
  });

  it("waits for goods until every part that is carried or collected was handed over or came to nothing", () => {
    const waits = (...parts: [string, string][]) => awaitsGoods({ seller_orders: parts.map(([status, delivery_method]) => ({ status, delivery_method })) });
    const open = ["placed", "confirmed", "paid", "ready", "out_for_delivery", "delivery_failed"];
    for (const status of API_STATUSES) {
      for (const method of ["seller_rider", "shop_collection"]) {
        expect(waits([status, method]), `${status} ${method}`).toBe(open.includes(status));
        expect(waits(["completed", "seller_rider"], [status, method]), `${status} ${method}`).toBe(open.includes(status));
      }
      // A file or a key is not looked at before it is paid.
      expect(waits([status, "digital"]), status).toBe(false);
    }
  });

  it("says when each step was reached, the newest time where it was reached twice", () => {
    const events = [event("placed", 8), event("confirmed", 9), event("ready", 10), event("out_for_delivery", 11), event("delivery_failed", 12), event("out_for_delivery", 15)];
    const at = orderSteps({ status: "out_for_delivery", delivery_method: "seller_rider", events })?.map((step) => step.at?.slice(11, 13) ?? null);
    expect(at).toEqual(["08", "09", "10", "15", null]);
  });
});
