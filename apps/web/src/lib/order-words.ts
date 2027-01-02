import { type Unit, unitWords } from "./units";
import type { Messages } from "./i18n";
import type { PayWords } from "./labels";

const pick = <T extends object, K extends keyof T>(from: T, keys: readonly K[]) => Object.fromEntries(keys.map((key) => [key, from[key]])) as Pick<T, K>;

const BUYER = [
  "actionFailed", "cancel", "cancelling", "movedOn", "problem", "received", "receiving",
  "reorder", "reordering", "reorderLead", "reorderDone", "reorderPriceChanged", "reorderUnavailable", "reorderChoice", "reorderChoose", "reorderNotNow", "reorderCartFull", "reorderOtherShops", "reorderGoToCart", "reorderFailed",
] as const satisfies readonly (keyof Messages["orders"])[];
/** What the buyer's buttons on an order send along (D-136). */
export type BuyerOrderWords = Pick<Messages["orders"], (typeof BUYER)[number]>;
export const buyerOrderWords = (orders: Messages["orders"]): BuyerOrderWords => pick(orders, BUYER);

const REPORT = ["goods", "howMany", "wish", "wish_another_piece", "wish_another_digital", "wish_part_back", "wish_all_back", "wish_unknown", "reportNext", "reportStaff", "markOne", "back", "whichFits", "whichFitsAny"] as const satisfies readonly (keyof Messages["settle"])[];
/** The words of "Report a problem" (D-176), on the buyer's page and a guest's. */
export const reportWords = (t: Pick<Messages, "orders" | "settle" | "problemType" | "units">, items: readonly { unit: Unit }[]) => ({
  units: unitWords(t, items),
  settle: pick(t.settle, REPORT), kind: t.orders.problemType, description: t.orders.problemDescription, send: t.orders.problemSend, types: t.problemType,
});

// What the shop's buttons on an order send along of MarkX's words: only their
// own. The seller centre's words alone are 7.5 KB on each page that carries all
// of them (page weight, D-084, D-134).
const SELLER = [
  "actionFailed", "attemptsLeft", "codeLabel", "codeLocked", "codeWrong", "confirm", "decline", "declineReason", "deliveryFailed", "dispatch", "failedReason", "formBack", "handover", "handoverHint",
  "markReady", "paymentMethod", "problemReply", "readyBy", "readyByLead", "recordPayment", "returnReason", "returned", "riderName", "riderPhone", "riderSame", "send", "toDo", "sendFar", "farLead", "farWho", "farRider", "farPhone", "farDay", "codeByPhone", "noCode", "noCodeHelp", "noCashByBus",
] as const satisfies readonly (keyof Messages["seller"])[];
const DIGITAL = ["keyFor", "keyHint", "release", "releaseLead"] as const satisfies readonly (keyof Messages["digital"])[];
const DIGITAL_PAY = ["sayNotReceived", "sayNotReceivedLead", "endOrder", "endOrderLead"] as const satisfies readonly (keyof Messages["digitalPay"])[];

// Of the checkout only what each way to pay is called: all its words were on every order of a shop (D-214).
const PAY = ["pay_cash", "pay_cash_shop", "pay_telebirr", "pay_bank_transfer", "pay_ethqr"] as const satisfies readonly (keyof PayWords["checkout"])[];

export type SellerOrderWords = Pick<Messages, "apiErrors"> & PayWords & {
  seller: Pick<Messages["seller"], (typeof SELLER)[number]>;
  digital: Pick<Messages["digital"], (typeof DIGITAL)[number]>;
  digitalPay: Pick<Messages["digitalPay"], (typeof DIGITAL_PAY)[number]>;
};

export const sellerOrderWords = (t: Messages): SellerOrderWords => ({
  seller: pick(t.seller, SELLER), digital: pick(t.digital, DIGITAL), digitalPay: pick(t.digitalPay, DIGITAL_PAY), checkout: pick(t.checkout, PAY), apiErrors: t.apiErrors,
});

// What both checkouts leave at home of the words of the cart and of ordering as a guest (D-187): those
// for other pages. Every word counts there, and Amharic weighs three times as much (D-084).
const without = <T extends object, K extends keyof T>(from: T, keys: readonly K[]) => Object.fromEntries(Object.entries(from).filter(([key]) => !keys.includes(key as K))) as Omit<T, K>;
const IN_THE_CART = [
  "fewer", "more", "problem_only", "problem_most", "newBuyersNever",
  "browse", "remove", "acceptChanges", "changesNotice", "problem_price_changed", "perSeller", "saveNote", "emptyLead", "deliveryLater", "accepted", "needsScript", "comesFree", "fetchOnly", "deliveryOnTop", "problem_not_here", "problem_none_left", "newBuyers",
] as const satisfies readonly (keyof Messages["cart"])[];
export type CartAtCheckout = Omit<Messages["cart"], (typeof IN_THE_CART)[number]>;
export const cartAtCheckout = (cart: Messages["cart"]): CartAtCheckout => without(cart, IN_THE_CART);
const ELSEWHERE = [
  "title", "signInInstead", "noTelegram", "orderAsGuest", "unavailable", "cancelHint", "cancelAsk", "cancelYes", "cancelNo", "cancelLate",
] as const satisfies readonly (keyof Messages["guest"])[];
export type GuestAtCheckout = Omit<Messages["guest"], (typeof ELSEWHERE)[number]>;
export const guestAtCheckout = (guest: Messages["guest"]): GuestAtCheckout => without(guest, ELSEWHERE);
const STEPS = ["checkout", "done", "address", "noAddress", "who", "delivery", "pickUp", "payment", "review"] as const satisfies readonly (keyof Messages["steps"])[];
export type StepsOfCheckout = Pick<Messages["steps"], (typeof STEPS)[number]>;
export const stepsOfCheckout = (steps: Messages["steps"]): StepsOfCheckout => pick(steps, STEPS);
