import { notFound } from "next/navigation";

/** What the API says about the thing a page is about (D-123). Only when there
 * is no such thing does the page say "not found"; an API that could not
 * answer is a fault, with its own page and "Try again", never "not found" or
 * "nothing here". */
export function found<T>(answer: { data?: T; response: Response }): T {
  if (answer.data !== undefined) return answer.data;
  if (answer.response.status === 404 || answer.response.status === 422) notFound();
  throw new Error(`the API answered ${answer.response.status}`);
}
