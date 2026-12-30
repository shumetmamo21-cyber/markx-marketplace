// How people type an amount of birr (D-189): "1500", "1,500", "1 500 ብር", "1500.5", "1፣500 birr". The
// bot reads it by the same rules (`typed_birr` in apps/api/markx/core/money.py), and one list of
// examples holds the two together (apps/api/tests/fixtures/typed_amounts.json).

const CURRENCY = "(?:birr|br\\.?|etb|\u1265\u122d)"; // the last one is birr in Amharic letters
// Digits, or groups of three with one sign between them (a comma, the Ethiopic comma, or a space of any
// kind), and at most two digits after a point or a comma.
const TYPED = new RegExp(`^(?:${CURRENCY}\\s*)?(\\d+|[1-9]\\d{0,2}([,፣\\s])\\d{3}(?:\\2\\d{3})*)(?:([.,፣])(\\d{1,2}))?(?:\\s*${CURRENCY})?$`, "i");
const MOST_BIRR_DIGITS = 8;
/** The same for a field that works without a script: a browser reads it with the `v` flag, and has no
 * way to say that both signs of "1,234,567" are one. The page that reads it looks again. */
export const AMOUNT_PATTERN = "\\s*(ETB|\u1265\u122d)?\\s*(\\d{1,8}|[1-9]\\d{0,2}([,፣\\s]\\d{3})+)([.]\\d{1,2})?\\s*([Bb]irr|ETB|\u1265\u122d)?\\s*";

/** In santim, nothing ("0") included. Null when it is no amount, or could mean two things: "1.500" may
 * be one birr and a half or fifteen hundred, and nobody guesses which. */
export function typedSantim(text: string): number | null {
  const match = TYPED.exec(text.trim());
  if (!match) return null;
  const [, whole = "", between = "", point = "", santim = ""] = match;
  if (between.trim() && point && point !== ".") return null; // "1,500,50": the same sign for two things
  const birr = whole.replace(/\D/g, "");
  if (birr.length > MOST_BIRR_DIGITS) return null;
  return Number(birr) * 100 + Number(santim.padEnd(2, "0"));
}

/** An amount above zero as people type it, in santim; null for anything else. */
export function amountToSantim(text: string): number | null {
  return typedSantim(text) || null;
}

/** Santim as a form shows them to be corrected: "555" or "555.50". */
export function santimAsTyped(santim: number): string {
  return santim % 100 ? (santim / 100).toFixed(2) : String(santim / 100);
}
