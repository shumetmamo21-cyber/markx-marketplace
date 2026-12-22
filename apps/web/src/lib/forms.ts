/** Whether anything was typed or chosen in a form whose fields begin empty:
 * words that must not be passed over (D-124). */
export function isTyped(form: HTMLFormElement): boolean {
  return [...new FormData(form).values()].some((value) => String(value).trim() !== "");
}
