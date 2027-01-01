import { NextResponse, type NextRequest } from "next/server";

import { cookieName, isSecure } from "@/lib/cookies";
import { DEFAULT_LOCALE, isLocale } from "@/lib/i18n";
import { searchEnginesMayList } from "@/lib/link-card";
import { NOT_FOUND_HEADER, hasPage } from "@/lib/pages";
import { SHOP_PLACE_HEADER } from "@/lib/shop-next";
import { appBegins } from "@/lib/shell";
import { STAFF_PLACE_HEADER } from "@/lib/staff-next";

// Every page lives under /am or /en (blueprint F.1). An address without one
// goes to the language the visitor chose last, or Amharic.
export function proxy(request: NextRequest) {
  const response = answer(request);
  // D-141: said on every page, and not in robots.txt, which would keep the chats from
  // reading the card of a link as well.
  if (!searchEnginesMayList(process.env)) response.headers.set("X-Robots-Tag", "noindex, nofollow");
  // The switch for smaller pictures is gone (D-179), and what a browser remembered of it with it.
  if (request.cookies.has(GONE_COOKIE)) response.cookies.delete(GONE_COOKIE);
  return response;
}

const GONE_COOKIE = "markx_lite";

function answer(request: NextRequest): NextResponse {
  const { pathname } = request.nextUrl;
  // The app asks for a page of the site (D-204): first its tab learns that it is the app.
  if (request.nextUrl.searchParams.has("app")) return new NextResponse(appBegins(isSecure()), { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
  const [, first = "", word = ""] = pathname.split("/");
  if (isLocale(first)) {
    if (word === "admin" || word === "seller") {
      // Whoever has to sign in first comes back to the page they were led to (D-150, D-166).
      const headers = new Headers(request.headers);
      headers.set(word === "admin" ? STAFF_PLACE_HEADER : SHOP_PLACE_HEADER, `${pathname}${request.nextUrl.search}`);
      return NextResponse.next({ request: { headers } });
    }
    if (hasPage(word)) return NextResponse.next();
    // No page has this address. A page that finds out by itself can only say
    // "not found" with an empty body, until the scripts are there; answered
    // here, the words come with the first answer (D-123).
    const headers = new Headers(request.headers);
    headers.set(NOT_FOUND_HEADER, "1");
    return NextResponse.rewrite(request.nextUrl, { status: 404, request: { headers } });
  }
  // Back from Google (D-205): in the language in which the person went there.
  const google = pathname === "/google" ? (request.nextUrl.searchParams.get("state") ?? "").split(".")[0] : "";
  const remembered = google || (request.cookies.get(cookieName("lang", isSecure()))?.value ?? "");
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
