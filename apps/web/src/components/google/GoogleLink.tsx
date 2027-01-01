import type { Locale } from "@/lib/i18n";

import { PageLink } from "../PageLink";
import { GOOGLE_LOOK, GoogleSign } from "./GoogleLook";

/** "Continue with Google" (D-205) on the pages for signing in: a link to the page that goes there, so
 * that these pages carry nothing more for it. */
export function GoogleLink({ lang, next, children }: { lang: Locale; next: string; children: string }) {
  return <div data-google=""><PageLink href={`/${lang}/google?go=1&next=${encodeURIComponent(next)}`} className={GOOGLE_LOOK}><GoogleSign />{children}</PageLink></div>;
}
