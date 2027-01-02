/** What the page itself refuses, before anything is sent, stands at its field like what the browser refuses
 * (`lib/at-the-field.ts`, D-211), and goes with the next letter that is typed there. */
export function wrongAt(form: HTMLFormElement, name: string, words: string): void {
  const field = form.elements.namedItem(name) as HTMLInputElement;
  field.setCustomValidity(words);
  field.addEventListener("input", () => field.setCustomValidity(""), { once: true });
  field.reportValidity();
}
