// The four texts of MarkX's rules as the founder writes them on a phone (D-153): plain
// lines, with a sign in front of some. The same reading of it stands in the preview, on the
// page and on paper, so what the founder sees there is what is published.

/** The four texts, in the order in which they are shown. */
export const RULE_KINDS = ["buyers", "shops", "privacy", "returns"] as const;
export type RuleKind = (typeof RULE_KINDS)[number];

export function isRuleKind(value: string): value is RuleKind {
  return (RULE_KINDS as readonly string[]).includes(value);
}

/** Some words of a line. `gap`: a gap for the lawyer, which nobody can publish. */
export type Piece = { text: string; as?: "bold" | "gap" };
export type Block = { kind: "heading" | "text"; words: Piece[] } | { kind: "list"; items: Piece[][] };

/** Whatever speaks of the lawyer between brackets, and the words themselves without them. As
 * `GAP` in the API, which refuses to publish it. */
const GAP = String.raw`\[[^\]\n]*(?:[Ll][Aa][Ww][Yy][Ee][Rr]|ጠበቃ)[^\]\n]*\]?|\bFOR (?:THE|A) LAWYER\b|ለጠበቃው?\s*[፦:]`;
const MARKED = new RegExp(String.raw`\*\*([^*\n]+)\*\*|(${GAP})`, "g");

/** A line's words, with what stands between two stars bold. */
export function pieces(line: string): Piece[] {
  const found: Piece[] = [];
  let from = 0;
  for (const match of line.matchAll(MARKED)) {
    if (match.index > from) found.push({ text: line.slice(from, match.index) });
    found.push(match[1] !== undefined ? { text: match[1], as: "bold" } : { text: match[2] ?? "", as: "gap" });
    from = match.index + match[0].length;
  }
  if (from < line.length) found.push({ text: line.slice(from) });
  return found;
}

/** "# " begins a heading and "- " a point of a list; every other line is a paragraph. */
export function blocks(body: string): Block[] {
  const found: Block[] = [];
  let open: Piece[][] | null = null;
  for (const raw of body.split(/\r?\n/)) {
    const line = raw.trim();
    const point = /^[-•*]\s+(.+)$/.exec(line);
    if (point) {
      if (!open) found.push({ kind: "list", items: (open = []) });
      open.push(pieces(point[1] ?? ""));
      continue;
    }
    if (!line) continue; // an empty line between two points does not end their list
    open = null;
    const heading = /^#{1,3}\s*(\S.*)$/.exec(line);
    found.push(heading ? { kind: "heading", words: pieces(heading[1] ?? "") } : { kind: "text", words: pieces(line) });
  }
  return found;
}

/** How many gaps for the lawyer are left. */
export function gapsIn(body: string): number {
  return body.match(new RegExp(GAP, "g"))?.length ?? 0;
}

/** Puts a sign in front of the lines that are marked, or takes it away where all have it.
 * Returns the new text and what is marked in it. */
export function withSign(body: string, from: number, to: number, sign: "# " | "- "): { body: string; from: number; to: number } {
  const start = body.lastIndexOf("\n", from - 1) + 1;
  const next = body.indexOf("\n", to);
  const end = next === -1 ? body.length : next;
  const lines = body.slice(start, end).split("\n");
  const all = lines.some((line) => line.trim()) && lines.every((line) => !line.trim() || line.startsWith(sign));
  const plain = (line: string) => line.replace(/^(?:#{1,3}\s*|[-•]\s+)/, "");
  const changed = lines.map((line) => (all ? plain(line) : line.trim() || lines.length === 1 ? sign + plain(line) : line)).join("\n");
  return { body: body.slice(0, start) + changed + body.slice(end), from: start, to: start + changed.length };
}

/** A published version. "replaced": a newer one took its place before its day, or on it, so
 * that it never holds. */
export type RuleVersion = { version: number; holds_from: string; state: "holds" | "coming" | "held" | "replaced" };

/** The version that will hold next, when one is published and its day has not come. The
 * list is newest first, and of the ones whose day will come the newest holds last. */
export function coming<V extends RuleVersion>(versions: readonly V[]): V | null {
  return versions.filter((one) => one.state === "coming").at(-1) ?? null;
}
