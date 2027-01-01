// The one program that a phone keeps running for MarkX (D-203): it shows news while no page is open, and
// answers when there is no network. `app/sw.js/route.ts` sends it, whole, as `sw.js`: everything that it
// needs without a network stands in it, so nothing of an older version can be left beside it.
//
// It never answers for a page while there is a network: every page comes from the server, so after a
// launch no phone stays on an old version. What it keeps are the codes for the door (`names.ts`).
//
// `worker` and `off` are sent as text and run by themselves: nothing from outside them may be used.
import type { KeptOrder } from "./names";

export type Words = {
  title: string;
  lead: string;
  again: string;
  orders: string;
  order: string;
  asOf: string;
  handover: string;
  warning: string;
};
export type Given = {
  release: string;
  brand: string;
  mine: string;
  kept: string;
  days: number;
  words: { am: Words; en: Words };
  /** What a page runs when the network goes (`gone.ts`). */
  gone: string;
  style: string;
};

type Work = Event & { waitUntil: (done: Promise<unknown>) => void };
type Fetching = Work & { request: Request; preloadResponse?: Promise<Response | undefined>; respondWith: (answer: Promise<Response> | Response) => void };
type Pushed = Work & { data: { json: () => unknown } | null };
type Pressed = Work & { notification: Notification & { data?: { path?: string } } };
type Page = { url: string; focus: () => Promise<Page>; navigate: (to: string) => Promise<Page | null> };
export type Scope = {
  addEventListener: (event: string, does: (event: never) => void) => void;
  skipWaiting: () => Promise<void>;
  clients: { claim: () => Promise<void>; matchAll: (how: object) => Promise<Page[]>; openWindow: (to: string) => Promise<unknown> };
  registration: ServiceWorkerRegistration & { navigationPreload?: { enable: () => Promise<void> } };
  caches: CacheStorage;
  location: { origin: string };
  fetch: typeof fetch;
};

export function worker(w: Scope, given: Given): void {
  const page = (body: string) =>
    new Response(body, { status: 200, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
  const safe = (text: string) => text.replace(/[&<>"']/g, (sign) => `&#${sign.charCodeAt(0)};`);
  const say = (words: string, code: string) => safe(words.replace("{code}", code));

  /** A page of its own, in both languages: the phone's language is not known without the server. */
  function whole(title: string, body: string): Response {
    // Back when the network is: asked every few seconds, and at once when the phone says so.
    const back = `(function(){function look(){fetch("/healthz",{cache:"no-store"}).then(function(r){if(r.ok)location.reload()}).catch(function(){})}addEventListener("online",look);setInterval(look,5000);var b=document.querySelector("button");if(b)b.onclick=function(){location.reload()}})()`;
    return page(`<!doctype html><html lang="am"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${safe(title)} · ${safe(given.brand)}</title><style>${given.style}</style></head><body><header>${safe(given.brand)}</header><main id="main">${body}</main><script>${back}</script></body></html>`);
  }

  async function orders(): Promise<{ path: string; order: KeptOrder }[]> {
    const found: { path: string; order: KeptOrder }[] = [];
    for (const name of [given.mine, given.kept]) {
      if (!(await w.caches.has(name))) continue;
      const box = await w.caches.open(name);
      for (const request of await box.keys()) {
        const order = (await (await box.match(request))?.json()) as KeptOrder | undefined;
        const url = new URL(request.url);
        if (order && order.at > Date.now() - given.days * 86_400_000 && !(order.until && order.until < Date.now())) found.push({ path: url.pathname + url.search, order });
        else await box.delete(request);
      }
    }
    return found.sort((a, b) => b.order.at - a.order.at);
  }

  /** The page of an order without an account may never be opened again once the goods are there. So while there
   * is a network it is asked, twice a day at most, whether there is still a code for the door: an order that has
   * ended goes from here (D-211). */
  async function ended(): Promise<void> {
    if (!(await w.caches.has(given.kept))) return;
    await orders(); // what is too old goes
    const box = await w.caches.open(given.kept);
    for (const request of await box.keys()) {
      const order = (await (await box.match(request))?.json()) as KeptOrder | undefined;
      if (!order || (order.looked ?? order.at) > Date.now() - 43_200_000) continue;
      const url = new URL(request.url);
      const answer = await w.fetch(`/api/v1${url.pathname.replace(/^\/(?:am|en)/, "")}${url.search}`, { headers: { Accept: "application/json" } });
      const now = answer.ok ? ((await answer.json()) as { seller_orders?: { handover_code?: string | null }[] }) : null;
      if (now ? !now.seller_orders?.some((part) => part.handover_code) : answer.status === 403 || answer.status === 404 || answer.status === 410) await box.delete(request);
      else {
        // The page may have kept newer codes meanwhile: what is there now gets the time, and not what was read before.
        const there = (await (await box.match(request))?.json()) as KeptOrder | undefined;
        if (there) await box.put(request, new Response(JSON.stringify({ ...there, looked: Date.now() })));
      }
    }
  }

  /** What stands in the place of a page while there is no network. */
  async function without(url: URL): Promise<Response> {
    const both = (["am", "en"] as const).map((lang) => [lang, given.words[lang]] as const);
    const all = await orders();
    const this_ = all.find(({ path }) => path === url.pathname + url.search);
    if (this_) {
      const { order } = this_;
      const t = given.words[order.lang];
      return whole(
        t.order.replace("{code}", order.code),
        `<div lang="${order.lang}"><p class="note" role="status"><b>${safe(t.title)}</b> ${safe(t.asOf.replace("{when}", order.when))}</p><h1>${say(t.order, order.code)}</h1>` +
          order.parts.map((part) => `<section><h2>${safe(part.shop)}</h2><p>${safe(part.status)}</p><p class="b">${safe(t.handover)}</p><p class="code" aria-label="${safe(part.code.split("").join(" "))}">${safe(part.code)}</p><p>${safe(t.warning)}</p></section>`).join("") +
          `<button type="button">${safe(t.again)}</button></div>`,
      );
    }
    return whole(
      given.words.en.title,
      both.map(([lang, t], at) => `<div lang="${lang}"><${at ? "h2" : "h1"}>${safe(t.title)}</${at ? "h2" : "h1"}><p>${safe(t.lead)}</p>${all.length ? `<p class="b">${safe(t.orders)}</p><ul>${all.map(({ path, order }) => `<li><a href="${safe(path)}">${say(t.order, order.code)}</a></li>`).join("")}</ul>` : ""}</div>`).join("<hr>") +
        `<button type="button">${both.map(([lang, t]) => `<span lang="${lang}">${safe(t.again)}</span>`).join(" / ")}</button>`,
    );
  }

  w.addEventListener("install", (event: Work) => event.waitUntil(w.skipWaiting()));
  w.addEventListener("activate", (event: Work) =>
    event.waitUntil(
      (async () => {
        // The browser asks for a page while this program starts: no page waits for it.
        await w.registration.navigationPreload?.enable().catch(() => undefined);
        await w.clients.claim();
      })(),
    ),
  );

  w.addEventListener("fetch", (event: Fetching) => {
    const { request } = event;
    const url = new URL(request.url);
    if (url.origin !== w.location.origin) return;
    if (request.method === "POST") {
      // Somebody signs in or out here: the codes of whoever was signed in go.
      if (/^\/api\/v1\/(auth|telegram-app)\//.test(url.pathname)) event.waitUntil(w.caches.delete(given.mine));
      // And with whoever signs out the news that still stand on the screen.
      if (/^\/api\/v1\/auth\/sign-out/.test(url.pathname)) event.waitUntil(w.registration.getNotifications().then((all) => all.forEach((one) => one.close()), () => undefined));
      return;
    }
    if (request.method !== "GET") return;
    if (url.pathname === "/gone.js") return event.respondWith(new Response(given.gone, { headers: { "Content-Type": "text/javascript; charset=utf-8", "Cache-Control": "no-store" } }));
    // What the API makes as a page, such as a file that is fetched, is the API's own.
    if (request.mode !== "navigate" || url.pathname.startsWith("/api/")) return;
    event.respondWith(
      (async () => {
        try {
          const answer = (await event.preloadResponse) ?? (await w.fetch(request));
          event.waitUntil(ended().catch(() => undefined));
          return answer;
        } catch {
          return without(url);
        }
      })(),
    );
  });

  w.addEventListener("push", (event: Pushed) => {
    let said: { title?: string; body?: string; path?: string; lang?: string; tag?: string } = {};
    try {
      said = (event.data?.json() ?? {}) as typeof said;
    } catch {
      // The browser asks for something to be shown all the same.
    }
    event.waitUntil(
      w.registration.showNotification(said.title || given.brand, {
        body: said.body ?? "",
        lang: said.lang,
        // What has the same tag takes the place of what still stands there.
        tag: said.tag,
        icon: "/icon-192.png",
        badge: "/icon-badge.png",
        data: { path: said.path },
      } as NotificationOptions),
    );
  });

  w.addEventListener("notificationclick", (event: Pressed) => {
    event.notification.close();
    const path = event.notification.data?.path;
    // Only ever a page of this site.
    const to = new URL(typeof path === "string" && /^\/(?![/\\])/.test(path) ? path : "/", w.location.origin).href;
    event.waitUntil(
      (async () => {
        const open = await w.clients.matchAll({ type: "window", includeUncontrolled: true });
        const there = open.find((one) => one.url === to);
        if (there) return there.focus();
        // A page that is open may hold something typed: the news opens beside it.
        return w.clients.openWindow(to);
      })(),
    );
  });

  // The browser itself changed the address at which it is reached.
  w.addEventListener("pushsubscriptionchange", (event: Work & { oldSubscription?: PushSubscription | null; newSubscription?: PushSubscription | null }) =>
    event.waitUntil(
      (async () => {
        const before = event.oldSubscription;
        const key = before?.options.applicationServerKey;
        if (!before || !key) return;
        const now = event.newSubscription ?? (await w.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }));
        const { keys } = now.toJSON();
        await w.fetch("/api/v1/phone/moved", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-MarkX-Client": "web" },
          body: JSON.stringify({ before: before.endpoint, endpoint: now.endpoint, point: keys?.p256dh, secret: keys?.auth }),
        });
      })().catch(() => undefined),
    ),
  );
}

/** Switched off on the server: it takes away what it kept, says no more news, and itself. */
export function off(w: Scope, names: string[]): void {
  w.addEventListener("install", (event: Work) => event.waitUntil(w.skipWaiting()));
  w.addEventListener("activate", (event: Work) =>
    event.waitUntil(
      (async () => {
        await Promise.all(names.map((name) => w.caches.delete(name)));
        await (await w.registration.pushManager?.getSubscription())?.unsubscribe();
        await w.registration.unregister();
      })(),
    ),
  );
}
