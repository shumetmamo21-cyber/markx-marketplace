import { NextResponse, type NextRequest } from "next/server";

import { DEFAULT_LOCALE, LOCALE_COOKIE, isLocale } from "@/lib/i18n";
import { NOT_FOUND_HEADER, hasPage } from "@/lib/pages";

// Every page lives under /am or /en (blueprint F.1). An address without one
// goes to the language the visitor chose last, or Amharic.
export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const [, first = "", word = ""] = pathname.split("/");
  if (isLocale(first)) {
    if (hasPage(word)) return NextResponse.next();
    // No page has this address. A page that finds out by itself can only say
    // "not found" with an empty body, until the scripts are there; answered
    // here, the words come with the first answer (D-123).
    const headers = new Headers(request.headers);
    headers.set(NOT_FOUND_HEADER, "1");
    return NextResponse.rewrite(request.nextUrl, { status: 404, request: { headers } });
  }
  const remembered = request.cookies.get(LOCALE_COOKIE)?.value ?? "";
  const locale = isLocale(remembered) ? remembered : DEFAULT_LOCALE;
  const url = request.nextUrl.clone();
  url.pathname = `/${locale}${pathname === "/" ? "" : pathname}`;
  return NextResponse.redirect(url);
}

export const config = {
  // Not the API, Next's own files, the liveness check (D-091), or anything
  // with a file extension.
  matcher: ["/((?!api/|_next/|healthz$|.*\\.[a-zA-Z0-9]+$).*)"],
};
