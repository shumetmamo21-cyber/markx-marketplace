import { cache } from "react";

import type { components } from "./api/schema";
import { serverApi } from "./api/server";

export type PublishedRule = components["schemas"]["RuleVersionOut"];

/** The texts of MarkX's rules that are published (D-153), asked once for each page. None
 * until the founder publishes one, and none when MarkX does not answer: a page never waits
 * for its foot. */
export const publishedRules = cache(async (): Promise<PublishedRule[]> => {
  try {
    const { data } = await (await serverApi()).GET("/api/v1/rules", {});
    return data ?? [];
  } catch {
    return [];
  }
});
