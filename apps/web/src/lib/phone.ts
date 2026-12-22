// The ways an Ethiopian mobile number is written, as `markx/core/phone.py`
// reads them: phone.test.ts fails if the two ever differ.
export const MOBILE = /^(?:\+251|00251|251|0)?([79][0-9]{8})$/;

/** Whether what is typed has the shape of an Ethiopian mobile number. Only
 * for what a page says of it (D-124): the API decides, and also reads digits
 * of other scripts, of which only the number is looked at here. */
export function looksLikeMobile(typed: string): boolean {
  const compact = typed.trim().replace(/[\s\-().]/g, "");
  return MOBILE.test(compact) || (/[^\u0000-\u007F]/.test(compact) && /^\+?\p{Nd}{9,14}$/u.test(compact));
}

/** The reason to say when the API refused what was typed (D-124). A number too
 * short or too long to be one it turns away unread, with the code for any
 * answer it cannot read (`validation_failed`): the page says that it was the
 * number. */
export function refusedNumber(code: string, typed: string): string {
  return code === "validation_failed" && !looksLikeMobile(typed) ? "phone_invalid" : code;
}
