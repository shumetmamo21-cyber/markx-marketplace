"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

import { LOCALE_COOKIE, type Locale, otherLocale } from "@/lib/i18n";

// Always visible, and remembered (blueprint I.1, I.7). On a dark green bar it
// is outlined in white and its hover keeps the white text readable.
export function LanguageSwitch({ lang, label, title, onDark = false }: { lang: Locale; label: string; title: string; onDark?: boolean }) {
  const pathname = usePathname();
  const search = useSearchParams();
  const target = otherLocale(lang);
  const rest = pathname.replace(/^\/(am|en)(?=\/|$)/, "");
  const query = search.toString();
  return (
    <Link
      href={`/${target}${rest}${query ? `?${query}` : ""}`}
      hrefLang={target}
      lang={target}
      title={title}
      onClick={() => {
        document.cookie = `${LOCALE_COOKIE}=${target}; path=/; max-age=31536000; samesite=lax`;
      }}
      className={`inline-flex min-h-12 items-center rounded-full border px-3 text-sm font-semibold ${onDark ? "border-white/60 hover:bg-white/10" : "border-line hover:bg-white"}`}
    >
      {label}
    </Link>
  );
}
