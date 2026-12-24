import type { components } from "./api/schema";
import { fill } from "./i18n";

// Older texts whose number is one of MarkX's rules (D-145): the API gives it, from where
// the rule itself reads it, as for Help and the guide (D-142). So a text cannot fall
// behind its rule.

export type Rules = components["schemas"]["HelpOut"];

/** A number that did not arrive is not made up: the sentence shows a dash. */
const of = (rules: Rules | undefined, name: keyof Rules): string | number => {
  const value = rules?.[name];
  return typeof value === "number" ? value : "–";
};

/** The staff's texts with their numbers. */
export function staffRules<T extends Record<"viewDocument" | "exportsLead" | "accountsThroughTelegram" | "accountsWrongChecks" | "reportLookNote", string>>(a: T, rules: Rules | undefined): T {
  return {
    ...a,
    viewDocument: fill(a.viewDocument, { minutes: of(rules, "document_link_minutes") }),
    exportsLead: fill(a.exportsLead, { days: of(rules, "export_days_at_most") }),
    accountsThroughTelegram: fill(a.accountsThroughTelegram, { minutes: of(rules, "telegram_proof_minutes") }),
    accountsWrongChecks: fill(a.accountsWrongChecks, { days: of(rules, "wrong_checks_days") }),
    reportLookNote: fill(a.reportLookNote, { days: of(rules, "digital_look_again_days") }),
  };
}

/** Those of the form for a shop's own product. */
export function listingRules<T extends Record<"photosHint" | "madeToOrderDays", string>>(l: T, rules: Rules | undefined): T {
  return {
    ...l,
    photosHint: fill(l.photosHint, { max: of(rules, "photos_at_most") }),
    madeToOrderDays: fill(l.madeToOrderDays, { days: of(rules, "made_to_order_days_at_most") }),
  };
}
