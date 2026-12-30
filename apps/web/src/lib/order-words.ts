import type { Messages } from "./i18n";

const pick = <T extends object, K extends keyof T>(from: T, keys: readonly K[]) => Object.fromEntries(keys.map((key) => [key, from[key]])) as Pick<T, K>;

const BUYER = [
  "actionFailed", "cancel", "cancelling", "movedOn", "problem", "received", "receiving",
  "reorder", "reordering", "reorderLead", "reorderDone", "reorderPriceChanged", "reorderUnavailable", "reorderNotNow", "reorderCartFull", "reorderOtherShops", "reorderGoToCart", "reorderFailed",
] as const satisfies readonly (keyof Messages["orders"])[];
/** What the buyer's buttons on an order send along (D-136). */
export type BuyerOrderWords = Pick<Messages["orders"], (typeof BUYER)[number]>;
export const buyerOrderWords = (orders: Messages["orders"]): BuyerOrderWords => pick(orders, BUYER);

const REPORT = ["goods", "howMany", "wish", "wish_another_piece", "wish_another_digital", "wish_part_back", "wish_all_back", "wish_unknown", "reportNext", "reportStaff", "markOne", "back"] as const satisfies readonly (keyof Messages["settle"])[];
/** The words of "Report a problem" (D-176), on the buyer's page and a guest's. */
export const reportWords = (t: Pick<Messages, "orders" | "settle" | "problemType">) => ({
  settle: pick(t.settle, REPORT), kind: t.orders.problemType, description: t.orders.problemDescription, send: t.orders.problemSend, types: t.problemType,
});

// What the shop's buttons on an order send along of MarkX's words: only their
// own. The seller centre's words alone are 7.5 KB on each page that carries all
// of them (page weight, D-084, D-134).
const SELLER = [
  "actionFailed", "attemptsLeft", "codeLabel", "codeLocked", "codeWrong", "confirm", "decline", "declineReason", "deliveryFailed", "dispatch", "failedReason", "formBack", "handover", "handoverHint",
  "markReady", "paymentMethod", "problemReply", "readyBy", "readyByLead", "recordPayment", "returnReason", "returned", "riderName", "riderPhone", "riderSame", "send", "toDo", "sendFar", "farLead", "farWho", "farRider", "farPhone", "farDay", "codeByPhone", "noCode", "noCodeHelp",
] as const satisfies readonly (keyof Messages["seller"])[];
const DIGITAL = ["keyFor", "keyHint", "release", "releaseLead"] as const satisfies readonly (keyof Messages["digital"])[];
const DIGITAL_PAY = ["sayNotReceived", "sayNotReceivedLead", "endOrder", "endOrderLead"] as const satisfies readonly (keyof Messages["digitalPay"])[];

export type SellerOrderWords = Pick<Messages, "checkout" | "apiErrors"> & {
  seller: Pick<Messages["seller"], (typeof SELLER)[number]>;
  digital: Pick<Messages["digital"], (typeof DIGITAL)[number]>;
  digitalPay: Pick<Messages["digitalPay"], (typeof DIGITAL_PAY)[number]>;
};

export const sellerOrderWords = (t: Messages): SellerOrderWords => ({
  seller: pick(t.seller, SELLER), digital: pick(t.digital, DIGITAL), digitalPay: pick(t.digitalPay, DIGITAL_PAY), checkout: t.checkout, apiErrors: t.apiErrors,
});
