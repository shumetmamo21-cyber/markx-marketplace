"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { LOCALE_COOKIE, type Locale } from "@/lib/i18n";
import { CHECK } from "@/lib/icons";
import { inLanguage } from "@/lib/side-menu";
import { CHOICE } from "@/lib/ui";

import { Icon } from "./Icon";

/** The language of MarkX's pages (D-124): the same page in the other one, and
 * remembered for the next visit, as the header's switch does. Each language
 * is written in itself. */
export function LanguageChoice({ lang, names }: { lang: Locale; names: Record<Locale, string> }) {
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const router = useRouter();
  return (
    <ul className="grid gap-2 sm:grid-cols-2">
      {(["am", "en"] as const).map((code) => {
        const href = inLanguage(code, pathname, search);
        return (
          <li key={code}>
            <a
              href={href}
              lang={code}
              hrefLang={code}
              aria-current={code === lang ? "true" : undefined}
              className={`${CHOICE} justify-between font-semibold aria-[current=true]:border-highland aria-[current=true]:bg-mint`}
              onClick={(event) => {
                document.cookie = `${LOCALE_COOKIE}=${code}; path=/; max-age=31536000; samesite=lax`;
                if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                event.preventDefault();
                if (code !== lang) router.replace(href);
              }}
            >
              {names[code]}
              {code === lang ? <Icon d={CHECK} className="h-5 w-5 text-highland" /> : null}
            </a>
          </li>
        );
      })}
    </ul>
  );
}
