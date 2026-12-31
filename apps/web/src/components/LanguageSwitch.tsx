"use client";

import { usePathname, useSearchParams } from "next/navigation";

import { LOCALE_COOKIE, type Locale, otherLocale } from "@/lib/i18n";

import { PageLink } from "./PageLink";

// Always visible, and remembered (blueprint I.1, I.7). On a dark green bar it
// is outlined in white and its hover keeps the white text readable.
// `className`: a plain link among others, as in the foot of the page, in place of the pill.
export function LanguageSwitch({ lang, label, title, onDark = false, className }: { lang: Locale; label: string; title: string; onDark?: boolean; className?: string }) {
  const pathname = usePathname();
  const search = useSearchParams();
  const target = otherLocale(lang);
  const rest = pathname.replace(/^\/(am|en)(?=\/|$)/, "");
  const query = search.toString();
  return (
    <PageLink
      href={`/${target}${rest}${query ? `?${query}` : ""}`}
      hrefLang={target}
      lang={target}
      title={title}
      onClick={() => {
        document.cookie = `${LOCALE_COOKIE}=${target}; path=/; max-age=31536000; samesite=lax`;
      }}
      // 48 px to tap; what is drawn is a small pill inside it.
      className={className ?? "group inline-flex min-h-12 items-center px-1"}
    >
      {className ? label : <span className={`rounded-full border px-1.5 py-1 min-[360px]:px-2.5 text-xs font-semibold ${onDark ? "border-white/60 group-hover:bg-white/10" : "border-line group-hover:bg-white"}`}>{label}</span>}
    </PageLink>
  );
}
