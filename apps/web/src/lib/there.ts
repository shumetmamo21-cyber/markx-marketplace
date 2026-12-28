import { errorCode } from "./api/code";

/** Asks the API with the buyer's place. A town that was taken off the list since is as if none were
 * chosen: the page never fails because of what a browser remembers. */
export async function asked<Answer extends { error?: unknown }>(zone: string | undefined, ask: (zone?: string) => Promise<Answer>): Promise<Answer> {
  const answer = await ask(zone);
  return zone && errorCode(answer.error) === "zone_not_found" ? ask() : answer;
}
