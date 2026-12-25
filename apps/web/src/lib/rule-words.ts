import type { ErrorTexts, Messages } from "./i18n";
import type { RuleKind } from "./rule-text";

/** Every refusal that writing and publishing MarkX's rules can get (D-153);
 * `rule-words.test.ts` holds the list to the API's own code. */
export const RULE_ERRORS = [
  "network_unavailable",
  "not_authenticated",
  "permission_denied",
  "rate_limited",
  "rules_day_is_over",
  "rules_day_too_far",
  "rules_draft_changed",
  "rules_gap_left",
  "rules_language_missing",
  "rules_language_swapped",
  "rules_not_saved",
  "server_unavailable",
  "staff_code_invalid",
  "unknown",
  "validation_failed",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

const EDITOR = [
  "write", "writeHow", "language", "language_am", "language_en", "heading", "point", "field", "notSaved", "allSaved", "firstDraft", "save", "preview",
  "publish", "publishLead", "publishGaps", "publishSaveFirst", "publishSure", "publishYes", "publishNo", "holdsFrom",
  "restored", "restoredOver", "dropMine", "published",
] as const satisfies readonly (keyof Messages["rules"])[];

export type EditorTexts = ErrorTexts & { rules: Pick<Messages["rules"], (typeof EDITOR)[number]> & { titles: Record<"am" | "en", string> } };

/** What the editor shows, and no more. `titles`: the text's own name in both languages. */
export function editorWords(t: Pick<Messages, "apiErrors" | "rules">, kind: RuleKind, both: Record<"am" | "en", Pick<Messages, "rules">>): EditorTexts {
  return {
    apiErrors: Object.fromEntries(RULE_ERRORS.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"],
    rules: {
      ...(Object.fromEntries(EDITOR.map((word) => [word, t.rules[word]])) as Pick<Messages["rules"], (typeof EDITOR)[number]>),
      titles: { am: both.am.rules.names[kind], en: both.en.rules.names[kind] },
    },
  };
}
