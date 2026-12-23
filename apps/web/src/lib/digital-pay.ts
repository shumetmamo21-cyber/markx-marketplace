import type { components } from "./api/schema";

type Payment = components["schemas"]["DigitalPaymentOut"];
export type PayTo = NonNullable<Payment["pay_to"]>;

/** Where a digital payment stands for its buyer (D-132): nothing said yet,
 * said and waiting for the shop, or answered with "not received". */
export type Said = "nothing" | "waiting" | "not_received";

export function lastSaid(payment: Pick<Payment, "claims">): Said {
  const last = payment.claims.at(-1);
  return !last ? "nothing" : last.answer ? "not_received" : "waiting";
}

/** A telebirr number as people type it into telebirr: "0911 000 999". A bank
 * account as it was written. */
export function shownNumber(to: Pick<PayTo, "kind" | "account_number">): string {
  const number = to.account_number ?? "";
  const mobile = to.kind === "telebirr" ? /^\+251(\d{3})(\d{3})(\d{3})$/.exec(number) : null;
  return mobile ? `0${mobile[1]} ${mobile[2]} ${mobile[3]}` : number;
}

/** The same without spaces, to be pasted. */
export function copiedNumber(to: Pick<PayTo, "kind" | "account_number">): string {
  return shownNumber(to).replace(/ /g, "");
}

/** A reference as the API takes it: capital letters, digits and the few signs
 * banks use, 4 to 40 of them. Null for anything else. */
export function cleanReference(raw: string): string | null {
  const reference = raw.replace(/\s/g, "").toUpperCase();
  return /^[A-Z0-9][A-Z0-9/._-]{3,39}$/.test(reference) ? reference : null;
}
