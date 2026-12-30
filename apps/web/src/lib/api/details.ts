/** What a refusal of the API says beside its code. In a file of its own: some pages that need it are nearly
 * full (page weight, D-084). */
export function detailsOf(error: unknown): Record<string, unknown> {
  const details = (error as { error?: { details?: unknown } } | null | undefined)?.error?.details;
  return details && typeof details === "object" ? (details as Record<string, unknown>) : {};
}
