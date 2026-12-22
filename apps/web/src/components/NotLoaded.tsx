import type { Messages } from "@/lib/i18n";

/** Instead of one part of a page that the API could not answer for (D-124):
 * the rest of the page stands, and this part never reads as "nothing here". */
export function NotLoaded({ t }: { t: Pick<Messages, "apiErrors"> }) {
  return <p className="font-semibold text-clay">{t.apiErrors.server_unavailable}</p>;
}
