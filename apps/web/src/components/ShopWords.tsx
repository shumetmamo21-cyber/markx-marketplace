import type { Locale } from "@/lib/i18n";
import { langOf } from "@/lib/words-lang";

/** A shop's words inside a line (D-147): marked with their language where it is not the
 * page's, and nothing but the words elsewhere, on pages that count every byte. */
export function ShopWords({ children, page }: { children: string; page: Locale }) {
  const lang = langOf(children, page);
  return lang ? <span lang={lang}>{children}</span> : children;
}
