import type { ErrorTexts, Messages } from "./i18n";
import type { RuleKind } from "./rule-text";

/** What else can go wrong while the rules of MarkX are written or accepted (D-153). */
const ANYWHERE = ["network_unavailable", "not_authenticated", "permission_denied", "rate_limited", "server_unavailable", "unknown", "validation_failed"] as const satisfies readonly (keyof Messages["apiErrors"])[];

/** What accepting the terms for shops can come back with. */
export const ACCEPT_ERRORS = [...ANYWHERE, "markx_rules_changed", "seller_closed", "seller_not_found", "seller_session_required"] as const satisfies readonly (keyof Messages["apiErrors"])[];

const picked = (t: ErrorTexts, codes: readonly (keyof Messages["apiErrors"])[]) => Object.fromEntries(codes.map((code) => [code, t.apiErrors[code]])) as ErrorTexts["apiErrors"];

export const acceptErrors = (t: ErrorTexts): ErrorTexts["apiErrors"] => picked(t, ACCEPT_ERRORS);

const EDITOR = [
  "write", "writeHow", "language", "language_am", "language_en", "heading", "point", "field", "notSaved", "allSaved", "firstDraft", "save", "preview",
  "publish", "publishLead", "toldLead", "publishGaps", "publishSaveFirst", "publishSure", "publishYes", "publishNo", "holdsFrom",
  "restored", "restoredOver", "dropMine", "published",
] as const satisfies readonly (keyof Messages["rules"])[];

export type EditorTexts = ErrorTexts & { rules: Pick<Messages["rules"], (typeof EDITOR)[number]> & { titles: Record<"am" | "en", string> } };

/** What the editor shows, and no more. `titles`: the text's own name in both languages. */
export function editorWords(t: Pick<Messages, "apiErrors" | "rules">, kind: RuleKind, both: Record<"am" | "en", Pick<Messages, "rules">>): EditorTexts {
  return {
    // The refusals of writing and publishing stand with the texts of this page, so that no
    // other page carries them.
    apiErrors: { ...picked(t, ANYWHERE), ...t.rules.problems },
    rules: {
      ...(Object.fromEntries(EDITOR.map((word) => [word, t.rules[word]])) as Pick<Messages["rules"], (typeof EDITOR)[number]>),
      titles: { am: both.am.rules.names[kind], en: both.en.rules.names[kind] },
    },
  };
}
