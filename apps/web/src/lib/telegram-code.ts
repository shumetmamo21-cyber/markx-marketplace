// The code MarkX's bot shows, typed on the page where the step began (F-25,
// D-130). The API decides whether it is right; this only keeps the field tidy.
const DIGITS = 6;

/** What was typed or pasted, as at most six digits: spaces are left out,
 * digits of another script are read as what they stand for, and of a whole
 * message that was pasted the code remains, which stands first in it. */
export function codeDigits(typed: string): string {
  return typed
    .normalize("NFKC")
    .replace(/\p{Nd}/gu, (digit) => String(valueOf(digit)))
    .replace(/[^0-9]/g, "")
    .slice(0, DIGITS);
}

/** Unicode lists the ten digits of every script one after the other, from 0. */
function valueOf(digit: string): number {
  const at = digit.codePointAt(0) as number;
  let zero = at;
  while (at - zero < 9 && /\p{Nd}/u.test(String.fromCodePoint(zero - 1))) zero -= 1;
  return (at - zero) % 10;
}
