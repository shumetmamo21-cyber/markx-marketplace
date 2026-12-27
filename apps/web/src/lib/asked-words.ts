import { ASKED_KEY } from "./api/browser";
import type { Messages } from "./i18n";

// What somebody wrote for a shop before signing in (D-172): kept in this tab alone, for the way to
// the sign-in page and back, and gone once it is sent or the tab is closed.

export type Asked = { store: string; question: string; onlyForMe: boolean };

const HALF_AN_HOUR = 30 * 60_000;

export function keepAsked(product: string, asked: Asked, now = Date.now()): void {
  try {
    sessionStorage.setItem(ASKED_KEY, JSON.stringify({ product, at: now, ...asked }));
  } catch {
    // a browser that keeps nothing: the words are typed again
  }
}

export function askedBefore(product: string, now = Date.now()): Asked | null {
  try {
    const kept: unknown = JSON.parse(sessionStorage.getItem(ASKED_KEY) ?? "null");
    if (!kept || typeof kept !== "object") return null;
    const { product: of, at, store, question, onlyForMe } = kept as Record<string, unknown>;
    if (of !== product || typeof at !== "number" || now - at > HALF_AN_HOUR || at > now) return null;
    return typeof store === "string" && typeof question === "string" ? { store, question: question.slice(0, 300), onlyForMe: onlyForMe === true } : null;
  } catch {
    return null;
  }
}

export function forgetAsked(): void {
  try {
    sessionStorage.removeItem(ASKED_KEY);
  } catch {
    // nothing was kept
  }
}

/** Every error that a question can come back with; any other reads as `unknown`. */
export const ASK_ERRORS = [
  "question_leads_elsewhere", "question_waits", "question_limit_product", "question_limit_person", "question_limit_shop",
  "question_shop_not_found", "own_store_question", "restricted_goods", "rate_limited", "customer_session_required",
  "product_not_found", "validation_failed", "unknown",
] as const;

/** The words of the form, and only those: a product's page carries no other error (D-084). */
export function askTexts(t: Messages) {
  const q = t.questions;
  return {
    q: { ask: q.ask, shop: q.shop, label: q.label, hint: q.hint, onlyForMe: q.onlyForMe, onlyForMeHint: q.onlyForMeHint, send: q.send, signIn: q.signIn, signInHint: q.signInHint, back: q.back, sent: q.sent },
    apiErrors: Object.fromEntries(ASK_ERRORS.map((code) => [code, t.apiErrors[code]])) as Pick<Messages["apiErrors"], (typeof ASK_ERRORS)[number]>,
  };
}

export type AskTexts = ReturnType<typeof askTexts>;
