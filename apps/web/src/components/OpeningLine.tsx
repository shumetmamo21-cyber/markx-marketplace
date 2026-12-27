import type { Locale } from "@/lib/i18n";
import { CLOCK } from "@/lib/icons";
import { type Opening, type OpeningWords, openingWords } from "@/lib/shop-hours";

import { Icon } from "./Icon";

/** "Open now", or when the shop opens and answers (D-171). Nothing for a shop that has not said
 * its hours. */
export function OpeningLine({ opening, lang, t, className = "" }: { opening?: Opening | null; lang: Locale; t: OpeningWords; className?: string }) {
  if (!opening) return null;
  const { good, words } = openingWords(opening, lang, t);
  return (
    <p className={`flex items-start gap-1 text-sm font-semibold ${good ? "text-highland" : "text-clay"} ${className}`} data-opening={opening.state}>
      <Icon d={CLOCK} className="mt-0.5 h-4 w-4 shrink-0" />
      <span className="min-w-0 break-words">{words}</span>
    </p>
  );
}
