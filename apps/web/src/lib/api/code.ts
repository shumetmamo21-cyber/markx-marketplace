/** What the front door says, in each language, to a page that was open while the site moved to its own
 * name (D-197). Every page can meet it and hardly one has room for the words, so they come with the
 * answer itself (D-201). */
export const moved: { words?: Record<string, string> } = {};

/** The API's error code, for showing the right message. */
export function errorCode(error: unknown): string {
  const inner = (error as { error?: { code?: unknown; details?: unknown } } | null | undefined)?.error;
  if (typeof inner?.code !== "string") return "unknown";
  if (inner.code === "site_moved") moved.words = inner.details as Record<string, string>;
  return inner.code;
}
