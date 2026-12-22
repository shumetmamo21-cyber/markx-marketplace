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

/** The same for a screen of a shop's own, which not every role in the shop
 * may open (D-124): null when the API refuses it to this person, so that the
 * page says that, and not that there is nothing. */
export function allowed<T>(answer: { data?: T; response: Response }): T | null {
  return answer.response.status === 403 ? null : found(answer);
}

/** For a part of a page that the rest can do without: when the connection
 * breaks off, only that part could not be read, not the whole page. */
export async function tried<T>(call: Promise<T>): Promise<T | { data?: undefined }> {
  try {
    return await call;
  } catch {
    return {};
  }
}
