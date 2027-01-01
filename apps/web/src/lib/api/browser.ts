"use client";

import type { Client } from "openapi-fetch";

import { readCookie } from "../cookies";
import { errorCode } from "./code";
import type { paths } from "./schema";

export { errorCode };

/** Something that is the same as long as the same person is signed in here, in every tab;
 * undefined while nobody is. */
export const sessionMark = (): string | undefined => readCookie("csrf");

/** The API refuses a change without the app's header, and a signed-in change
 * without the session's CSRF token (docs/ARCHITECTURE.md). Both go on every
 * request that changes something. */
function changing(): Record<string, string> {
  const csrf = readCookie("csrf");
  return { "X-MarkX-Client": "web", ...(csrf ? { "X-CSRF-Token": decodeURIComponent(csrf) } : {}) };
}

// -- resilience (D-100) ----------------------------------------------------------
//
// Every call from the browser goes through here and never throws: when the
// connection drops, the request takes too long or something between the
// browser and the API answers instead of it (a proxy's 502 page, a crash's
// plain "Internal Server Error"), the caller gets an ordinary error with one
// of two codes, so its button or form is released and it can show words and
// a "try again" button (`ProblemNotice`). Nothing here changes what is sent.

/** The connection dropped, or the request took longer than the time limit. */
export const NETWORK_FAILED = "network_unavailable";
/** The server answered with a failure that is not the API's own (5xx). */
export const SERVER_FAILED = "server_unavailable";
const TOO_MANY = "rate_limited";

/** A call that took longer is given up (PROVISIONAL, D-100). Checkout is safe
 * to send again: it carries its idempotency key. */
export const REQUEST_TIMEOUT_MS = 30_000;
/** A photo or document upload over a slow mobile network gets longer. */
export const UPLOAD_TIMEOUT_MS = 120_000;

/** True for a failure of the connection or the server, which trying again
 * may cure; false for the API's own refusals, which it will not. */
export function isConnectionProblem(code: string): boolean {
  return code === NETWORK_FAILED || code === SERVER_FAILED;
}

/** Whether signing out is done: the API ended the session, or knows of none
 * any more. After any other answer the person is still signed in, and is told
 * so (D-133): the next one to use the phone would have their account. */
export function hasSignedOut(error: unknown): boolean {
  return !error || errorCode(error) === "not_authenticated";
}

/** Where the phone keeps what a shop typed for a new product (`lib/listing-draft.ts`). It
 * stands here, beside what every sign-out uses, because each page with a sign-out button
 * carries these bytes. */
export const DRAFT_KEY = "markx_draft";
/** And what the founder wrote for a rule and has not saved (`lib/rule-draft.ts`, D-153). */
export const RULE_DRAFT_KEY = "markx_rule_draft";

/** And what was typed while a shop applies (`lib/typed-kept.ts`, D-156). */
export const TYPED_KEY = "markx_typed";

/** And a question to a shop, in this tab alone (`lib/asked-words.ts`, D-172). */
export const ASKED_KEY = "markx_asked";

/** And an important step, while its owner signs in again (`lib/ask-again.ts`, D-190). */
export const STEP_KEY = "markx_step";

/** Somebody has signed out: nothing they typed stays on the phone (D-147). */
export function forgetDrafts(): void {
  try {
    for (const key of [DRAFT_KEY, RULE_DRAFT_KEY, TYPED_KEY]) localStorage.removeItem(key);
    for (const key of [ASKED_KEY, STEP_KEY]) sessionStorage.removeItem(key);
  } catch {
    // no storage, so nothing was kept
  }
}

/** The page is told that a call did not get through, also where the phone believes that it has a
 * network (D-203, `lib/phone/start.ts`). */
const noNetwork = () => globalThis.dispatchEvent?.(new Event("markx-lost"));

/** The error body for a failure, shaped like the API's own (`{error: {code}}`). */
function failureBody(code: typeof NETWORK_FAILED | typeof SERVER_FAILED | typeof TOO_MANY) {
  return { error: { code, message: "" } };
}

function failureResponse(code: typeof NETWORK_FAILED | typeof SERVER_FAILED | typeof TOO_MANY, status = 503): Response {
  return new Response(JSON.stringify(failureBody(code)), { status, headers: { "Content-Type": "application/json" } });
}

/** `fetch` with a time limit. The limit also covers reading the answer
 * (aborting stops the body too); the caller's own signal still works. */
function fetchWithin(input: Request | string, init: RequestInit | undefined, ms: number): Promise<Response> {
  const controller = new AbortController();
  const outer = init?.signal ?? (input instanceof Request ? input.signal : undefined);
  if (outer) {
    if (outer.aborted) controller.abort();
    else outer.addEventListener("abort", () => controller.abort(), { once: true });
  }
  // Not cleared when the headers arrive: the body may still hang. Aborting a
  // request that has finished does nothing.
  setTimeout(() => controller.abort(), ms);
  return globalThis.fetch(input, { ...init, signal: controller.signal });
}

/** An answer of 500 or more that does not carry the API's error code is
 * someone else's page (a proxy, a crash): replaced by `server_unavailable`. */
async function normalisedFailure(response: Response): Promise<Response | undefined> {
  if (response.status < 500 && response.status !== 429) return undefined;
  const body: unknown = await response.clone().json().catch(() => null);
  if (errorCode(body) !== "unknown") return undefined;
  // The proxy's own "too many requests" (D-133): the API's words for it.
  return failureResponse(response.status === 429 ? TOO_MANY : SERVER_FAILED, response.status);
}

type Given = { params?: { path?: object; query?: object }; body?: unknown; parseAs?: "json" | "blob" } & Pick<RequestInit, "signal" | "cache" | "keepalive">;

/** The route with what is asked for in it: `{order_id}` filled in, and the query behind it, a list as
 * the same name several times; nothing for what is missing. */
function addressOf(route: string, { path = {}, query = {} }: NonNullable<Given["params"]>): string {
  const place = route.replace(/\{(\w+)\}/g, (whole, name: string) => {
    const value: unknown = (path as Record<string, unknown>)[name];
    return value === undefined || value === null ? whole : encodeURIComponent(String(value));
  });
  const asked = Object.entries(query).flatMap(([name, value]) =>
    [value].flat().filter((one) => one !== undefined && one !== null).map((one) => `${name}=${encodeURIComponent(String(one))}`),
  );
  return asked.length ? `${place}?${asked.join("&")}` : place;
}

/** What is wrong stands at the field itself, and the page goes there (D-211): the browser's own words would be
 * in its own language, and the API names the field. Loaded with the first mistake. */
const atTheField = () => import("../at-the-field");
let sentFrom: HTMLFormElement | undefined;
if (typeof document !== "undefined") {
  const on = document.addEventListener.bind(document);
  on("submit", (event) => { sentFrom = event.target as HTMLFormElement; }, true);
  on("invalid", function say(event) {
    event.preventDefault();
    const field = event.target as HTMLInputElement;
    // Without a network the browser says it by itself.
    atTheField().then((m) => m.heard(field)).catch(() => {
      document.removeEventListener("invalid", say, true);
      field.reportValidity();
    });
  }, true);
}
const refused = (error: unknown, sent: unknown) => void atTheField().then((m) => m.refused({ error, sent }, sentFrom?.isConnected ? sentFrom : document)).catch(() => undefined);

/** The browser's API client, on the page's own origin: one call never throws. A network
 * failure, a time-out or an unreadable answer becomes `network_unavailable`. It is typed as
 * `openapi-fetch`, which the server side uses, and is a tenth of its size: every page carries it
 * (page weight, D-164). Exported for the tests, which give it a short time limit and (Node has no
 * page) an origin. */
export function createBrowserApi(timeoutMs = REQUEST_TIMEOUT_MS, baseUrl = "") {
  const caller = (method: string) => async (route: string, { params = {}, body, parseAs, ...init }: Given = {}) => {
    try {
      const headers = { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...(method === "GET" ? {} : changing()) };
      const request = new Request(baseUrl + addressOf(route, params), { ...init, method, headers, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body) });
      const answer = await fetchWithin(request, undefined, timeoutMs);
      const response = (await normalisedFailure(answer)) ?? answer;
      if (response.ok && parseAs === "blob") return { data: await response.blob(), response };
      const text = await response.text();
      if (response.ok) return { data: text ? (JSON.parse(text) as unknown) : undefined, response };
      let error: unknown = text;
      try {
        error = JSON.parse(text);
      } catch {
        // not the API's own words: `errorCode` says "unknown"
      }
      if (response.status === 422) refused(error, body);
      return { error, response };
    } catch {
      noNetwork();
      return { data: undefined, error: failureBody(NETWORK_FAILED), response: failureResponse(NETWORK_FAILED) };
    }
  };
  const ways = ["GET", "POST", "PUT", "PATCH", "DELETE"] as const;
  return Object.fromEntries(ways.map((way) => [way, caller(way)])) as unknown as Pick<Client<paths>, (typeof ways)[number]>;
}

export const browserApi = createBrowserApi();

/** A multipart upload (a photo) with the same headers as every other change.
 * The browser sets the multipart boundary itself. Never throws (D-100). */
export async function sendForm(path: string, form: FormData, timeoutMs = UPLOAD_TIMEOUT_MS): Promise<{ ok: boolean; status: number; body: unknown }> {
  try {
    const response = await fetchWithin(path, { method: "POST", body: form, headers: changing(), credentials: "same-origin" }, timeoutMs);
    const answer = (await normalisedFailure(response)) ?? response;
    const body: unknown = await answer.json().catch(() => null);
    if (answer.status === 422) refused(body, form);
    return { ok: answer.ok, status: answer.status, body };
  } catch {
    return { ok: false, status: 0, body: failureBody(NETWORK_FAILED) };
  }
}

/** A GET outside the typed client (a file download). Never throws: a failure
 * comes back as `{ ok: false, body }` with the API's error or one of the two
 * codes above. The caller reads the answer's body inside `readBody`, which is
 * guarded the same way. */
export async function getSafely<T>(path: string, readBody: (response: Response) => Promise<T>, timeoutMs = REQUEST_TIMEOUT_MS): Promise<{ ok: true; value: T } | { ok: false; body: unknown }> {
  try {
    const response = await fetchWithin(path, { credentials: "same-origin" }, timeoutMs);
    if (!response.ok) {
      const answer = (await normalisedFailure(response)) ?? response;
      return { ok: false, body: await answer.json().catch(() => null) };
    }
    return { ok: true, value: await readBody(response) };
  } catch {
    return { ok: false, body: failureBody(NETWORK_FAILED) };
  }
}
