import "server-only";

import { cookies, headers } from "next/headers";
import createClient from "openapi-fetch";

import { cookieName, isSecure } from "../cookies";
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

export async function serverApi() {
  const jar = await cookies();
  const incoming = await headers();
  return createClient<paths>({
    baseUrl: API_ORIGIN,
    cache: "no-store",
    fetch: remembering,
    // The visitor's address and the request id, as the proxy gave them (D-091).
    // Also where the page is open (D-204), for what is asked without cookies.
    headers: { ...forwardedHeaders(incoming), cookie: jar.toString(), ...((["in_tg", "shell"] as const).some((name) => jar.has(cookieName(name, isSecure()))) ? { "X-MarkX-Shell": "app" } : {}) },
  });
}
