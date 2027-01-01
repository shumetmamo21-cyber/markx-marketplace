import "server-only";

import { readFileSync } from "node:fs";
import { join } from "node:path";

const API_ORIGIN = process.env.MARKX_API_ORIGIN ?? "http://127.0.0.1:8000";
const KEPT_MS = Number(process.env.MARKX_SAME_FOR_ALL_SECONDS ?? 5) * 1000;
let kept: { until: number; on: boolean } | null = null;

/** The one switch for everything that MarkX does on a phone by itself (D-203, `phone.enabled`); null
 * while the API does not say. Every open page asks for it, so an answer is kept for some seconds. */
export async function phoneOn(): Promise<boolean | null> {
  if (kept && kept.until > Date.now()) return kept.on;
  try {
    const answer = await fetch(`${API_ORIGIN}/api/v1/phone`, { cache: "no-store", signal: AbortSignal.timeout(5_000) });
    if (!answer.ok) return null;
    kept = { until: Date.now() + KEPT_MS, on: ((await answer.json()) as { key: string | null }).key !== null };
    return kept.on;
  } catch {
    return null;
  }
}

let release: string | undefined;
/** Which version of the site this is: each build has a name of its own. */
export function releaseName(): string {
  try {
    release ??= readFileSync(join(process.cwd(), ".next/BUILD_ID"), "utf8").trim();
  } catch {
    release ??= "development";
  }
  return release;
}
