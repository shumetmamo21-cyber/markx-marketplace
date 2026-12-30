// How people type an amount of birr (D-189): "1500", "1,500", "1 500 ብር", "1500.5", "1፣500 birr". The
// bot reads it by the same rules (`typed_birr` in apps/api/markx/core/money.py), and one list of
// examples holds the two together (apps/api/tests/fixtures/typed_amounts.json).

const CURRENCY = "(?:birr|br\\.?|etb|\u1265\u122d)"; // the last one is birr in Amharic letters
// Digits, or groups of three with one sign between them (a comma, the Ethiopic comma, or a space of any
// kind), and at most two digits after a point or a comma.
const TYPED = new RegExp(`^(?:${CURRENCY}\\s*)?(\\d+|[1-9]\\d{0,2}([,፣\\s])\\d{3}(?:\\2\\d{3})*)(?:([.,፣])(\\d{1,2}))?(?:\\s*${CURRENCY})?$`, "i");
const MOST_BIRR_DIGITS = 8;
/** What nobody sees, and what comes along when a number is copied out of a message. */
const INVISIBLE = /[\x1c-\x1f\x85\u200b-\u200f\u2060\ufeff]/g;

const grouped = (sign: string) => `[1-9]\\d?(${sign}\\d{3}){2}|[1-9]\\d{0,2}${sign}\\d{3}`;
const WORD = "(ETB|etb|[Bb]irr|BIRR|[Bb]r[.]?|\u1265\u122d)";
/** The same for the price in the filter, which works without a script: what the page could not read, the
 * browser refuses with a sentence, and it is never left out in silence. One birr at least. */
export const PRICE_PATTERN = `\\s*(${WORD}\\s*)?(?=[^.]*[1-9])(\\d{1,8}|${[",", "፣", "\\s"].map(grouped).join("|")})([.]\\d{1,2})?\\s*${WORD}?\\s*`;

/** In santim, nothing ("0") included. Null when it is no amount, or could mean two things: "1.500" may
 * be one birr and a half or fifteen hundred, and nobody guesses which. "555,50" is 555 birr and 50 cents of
 * money that was paid; PROVISIONAL (P-189-3): in a `price` a comma before one or two digits is refused, for
 * a shop that means 12,500 and types "12,50" would sell for twelve birr and a half. */
export function typedSantim(text: string, { price = false } = {}): number | null {
  const match = TYPED.exec(text.replace(INVISIBLE, "").trim());
  if (!match) return null;
  const [, whole = "", between = "", point = "", santim = ""] = match;
  if (point && point !== "." && (price || between.trim())) return null; // "1,500,50": the same sign for two things
  const birr = whole.replace(/\D/g, "");
  if (birr.length > MOST_BIRR_DIGITS) return null;
  return Number(birr) * 100 + Number(santim.padEnd(2, "0"));
}

/** An amount above zero that was paid, as people type it, in santim; null for anything else. */
export function amountToSantim(text: string): number | null {
  return typedSantim(text) || null;
}

/** The same of a price. */
export function priceToSantim(text: string): number | null {
  return typedSantim(text, { price: true }) || null;
}

/** Santim as a form shows them to be corrected: "555" or "555.50". */
export function santimAsTyped(santim: number): string {
  return santim % 100 ? (santim / 100).toFixed(2) : String(santim / 100);
}
