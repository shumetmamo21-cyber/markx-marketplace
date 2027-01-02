import "server-only";

import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import createClient from "openapi-fetch";

import { cookieName, isSecure } from "../cookies";
import { STAFF_PAGES, STAFF_PLACE_HEADER, staffNext, staffSignIn } from "../staff-next";
import { forwardedHeaders } from "./forwarded";
import { rememberingFetch } from "./same-for-all";
import type { paths } from "./schema";

// Server components read the API directly, not through the public origin,
// and pass the visitor's own cookies so the API sees who is asking. Never
// cached: prices and stock are read fresh on every request (D-055). What is the
// same for everybody is kept for a few seconds (D-170, `same-for-all.ts`).
const API_ORIGIN = process.env.MARKX_API_ORIGIN ?? "http://127.0.0.1:8000";
const KEPT_SECONDS = Number(process.env.MARKX_SAME_FOR_ALL_SECONDS ?? 5);
const remembering = rememberingFetch((request) => fetch(request), KEPT_SECONDS);

/** Nobody but staff reads a page of the staff area. Its frame leads everybody else to the sign-in, but the page
 * is drawn at the same time: without this each stranger there was a fault in the log (D-211). */
async function onlyForStaff(place: string): Promise<void> {
  const [, lang = "am", page] = /^\/(am|en)\/admin(?:\/([a-z-]+))?/.exec(place) ?? [];
  if (page && !STAFF_PAGES.has(page)) return;
  const me = await (await import("../session")).getSignedIn();
  if (me?.session_kind !== "staff" || !me.staff) redirect(staffSignIn(staffNext(place, lang), lang));
}

/** `ofMe`: only who is signed in is asked for. `own`: nothing that is kept for everybody (D-216). */
export async function serverApi({ ofMe = false, own = false }: { ofMe?: boolean; own?: boolean } = {}) {
  const jar = await cookies();
  const incoming = await headers();
  const place = incoming.get(STAFF_PLACE_HEADER);
  if (place && !ofMe) await onlyForStaff(place);
  return createClient<paths>({
    baseUrl: API_ORIGIN,
    cache: "no-store",
    fetch: remembering,
    // The visitor's address and the request id, as the proxy gave them (D-091).
    // Also where the page is open (D-204), for what is asked without cookies.
    headers: { ...forwardedHeaders(incoming), cookie: jar.toString(), ...(own ? { "x-markx-own": "1" } : {}), ...((["in_tg", "shell"] as const).some((name) => jar.has(cookieName(name, isSecure()))) ? { "x-markx-shell": "app" } : {}) },
  });
}
