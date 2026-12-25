import { RULE_DRAFT_KEY } from "./api/browser";
import type { RuleKind } from "./rule-text";

// What the founder wrote for one of MarkX's rules and has not saved yet (D-153). It stays on
// the phone until it is saved: a tap on a link, the back button, a session that ended or a
// phone that threw the page away takes nothing. Signing out takes it away.

/** `revision`: the saved text it was written upon. */
export type Unsaved = { en: string; am: string; revision: number };

function read(): Partial<Record<RuleKind, Unsaved>> {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(RULE_DRAFT_KEY) ?? "{}");
    return kept && typeof kept === "object" && !Array.isArray(kept) ? kept : {};
  } catch {
    return {};
  }
}

function write(kept: Partial<Record<RuleKind, Unsaved>>): void {
  try {
    if (Object.keys(kept).length) localStorage.setItem(RULE_DRAFT_KEY, JSON.stringify(kept));
    else localStorage.removeItem(RULE_DRAFT_KEY);
  } catch {
    // a phone that keeps nothing: the browser asks before the page is left, as before
  }
}

export function keepUnsaved(kind: RuleKind, text: Unsaved): void {
  write({ ...read(), [kind]: { en: text.en, am: text.am, revision: text.revision } });
}

export function dropUnsaved(kind: RuleKind): void {
  const kept = read();
  delete kept[kind];
  write(kept);
}

/** What was written and never saved, unless it is what is saved by now. */
export function unsavedOf(kind: RuleKind, saved: { en: string; am: string }): Unsaved | null {
  const kept = read()[kind];
  if (typeof kept?.en !== "string" || typeof kept.am !== "string" || typeof kept.revision !== "number") return null;
  return kept.en === saved.en && kept.am === saved.am ? null : kept;
}
