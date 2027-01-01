import type { ErrorTexts, Messages } from "../i18n";

/** What the offer for this phone says, and why it did not work. */
export type PhoneWords = ErrorTexts & { phone: Omit<Messages["phone"], "goneTitle" | "goneLead" | "goneOrders" | "goneAsOf" | "gone" | "back"> };

const ERRORS = ["phone_cannot", "phone_off", "order_on_another_phone", "kept_order_over", "rate_limited", "not_authenticated", "network_unavailable", "server_unavailable", "unknown"] as const;

export function phoneWords(t: Messages): PhoneWords {
  // Those for a page without a network stand in the phone's own worker (`app/sw.js`).
  const { goneTitle: _1, goneLead: _2, goneOrders: _3, goneAsOf: _4, gone: _5, back: _6, ...phone } = t.phone;
  void [_1, _2, _3, _4, _5, _6];
  return { phone, apiErrors: Object.fromEntries(ERRORS.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"] };
}
