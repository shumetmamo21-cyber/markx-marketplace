import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { apiErrorText } from "./i18n";
import { DELIVERY_ERRORS, NOT_ON_AN_ORDER, OFFERS_ERRORS, ORDER_ERRORS, SHOP_ERRORS, STORE_ERRORS, withErrors } from "./page-errors";

const SRC = fileURLToPath(new URL("../", import.meta.url));
const API = fileURLToPath(new URL("../../../api/markx/", import.meta.url));
/** Said on the shop's page "Delivery" and on the staff's page "Places", and by no order (D-180); and on the
 * page of a product and the form for one, where its sizes are given (D-209). */
const ELSEWHERE = ["delivery/shops.py", "delivery/places_desk.py", "offers/sizes.py"];
const folder = (name: string) => readdirSync(join(API, name)).filter((file) => file.endsWith(".py") && !ELSEWHERE.includes(`${name}/${file}`)).map((file) => readFileSync(join(API, name, file), "utf8"));
const file = (name: string) => readFileSync(join(API, name), "utf8");
const OWN = ["network_unavailable", "server_unavailable", "unknown"];
/** The password once more, before a shop is closed or its money goes elsewhere (D-133, D-190). */
const PROOF = [
  file("accounts/passwords.py").match(/\ndef _refuse\([\s\S]*?\ndef _had_other_sessions\(/)![0],
  file("accounts/passwords.py").match(/\ndef prove_current_password\([\s\S]*?\ndef change_password\(/)![0],
  file("core/turns/busy.py"),
];

/** Each list, the pages that carry it, the parts of the API behind it, and the routes in it. */
const PAGES = {
  order: {
    codes: ORDER_ERRORS,
    pages: ["app/[lang]/(shop)/orders/[id]/page.tsx", "app/[lang]/(shop)/track/[id]/page.tsx"],
    sources: [...["orders", "core", "delivery", "offers", "payments", "images"].flatMap(folder), ...["accounts/deps.py", "accounts/service.py", "catalog/selectors.py", "catalog/visibility.py", "trust/conflict.py"].map(file)],
    // Its reviews have a list of their own (`review-words.ts`).
    // How many may be ordered is asked there as well (D-215): `checkout/room` refuses nothing of its own.
    routes: /^(?:me\/orders\/|cart\/|checkout\/room$|track\/|me\/reviews\/)/,
    // The same form, on the shop's side.
    elsewhere: /^seller\//,
  },
  "the shop's order (D-175)": {
    codes: ORDER_ERRORS,
    pages: ["app/[lang]/seller/[sellerId]/orders/[orderId]/page.tsx"],
    sources: [...["orders", "core", "delivery", "offers", "payments", "images"].flatMap(folder), ...["accounts/deps.py", "accounts/service.py", "catalog/selectors.py", "catalog/visibility.py", "trust/conflict.py"].map(file)],
    routes: /^seller\//,
    // The same forms, on the buyer's side.
    elsewhere: /^(?:me\/orders|track)\//,
  },
  shop: {
    codes: SHOP_ERRORS,
    pages: ["app/[lang]/seller/[sellerId]/page.tsx"],
    sources: [...["sellers", "core", "images", "offers"].flatMap(folder), ...["accounts/deps.py", "trust/conflict.py"].map(file), ...PROOF],
    routes: /^(?:seller\/|me\/prove$)/,
    elsewhere: null,
  },
  "a shop's store page (D-205)": {
    codes: STORE_ERRORS,
    pages: ["app/[lang]/seller/[sellerId]/store/page.tsx"],
    sources: [...["sellers", "core", "images"].flatMap(folder), ...["accounts/deps.py", "trust/conflict.py"].map(file), ...PROOF],
    routes: /^(?:seller\/|me\/prove$)/,
    elsewhere: null,
  },
  "a shop's offers (D-210)": {
    codes: OFFERS_ERRORS,
    pages: ["app/[lang]/seller/[sellerId]/offers/page.tsx"],
    sources: [...["sellers", "core", "images", "offers"].flatMap(folder), ...["accounts/deps.py", "trust/conflict.py", "offers/sizes.py"].map(file), ...PROOF],
    routes: /^seller\//,
    elsewhere: null,
  },
  "a shop's deliveries (D-180)": {
    codes: DELIVERY_ERRORS,
    pages: ["app/[lang]/seller/[sellerId]/delivery/page.tsx"],
    sources: [...["sellers", "core", "images", "offers"].flatMap(folder), ...["accounts/deps.py", "trust/conflict.py", "delivery/shops.py"].map(file), ...PROOF],
    routes: /^(?:seller|delivery)\//,
    elsewhere: null,
  },
};

/** The components a page draws, and theirs. */
function drawn(from: string, seen = new Set<string>()): Set<string> {
  const source = readFileSync(join(SRC, from), "utf8");
  for (const [, path] of source.matchAll(/from "((?:@|\.{1,2})\/[^"]*)"/g)) {
    const next = `${path!.startsWith("@/") ? path!.slice(2) : join(from, "..", path!)}.tsx`;
    if (!next.startsWith("components/") || seen.has(next) || !existsSync(join(SRC, next))) continue;
    seen.add(next);
    drawn(next, seen);
  }
  return seen;
}

describe.each(Object.entries(PAGES))("the refusals of a page: %s", (_, { codes, pages, sources, routes, elsewhere }) => {
  it("are those its parts of the API can give, and no others", () => {
    const code = sources.join("\n");
    const all = Object.keys(en.apiErrors).filter((one) => code.includes(`"${one}"`));
    // What the same parts say where an order is placed or goods are listed (D-205): each is really one of theirs.
    const elsewhereSaid: readonly string[] = codes === ORDER_ERRORS ? NOT_ON_AN_ORDER : [];
    expect(elsewhereSaid.filter((one) => !all.includes(one))).toEqual([]);
    const given = all.filter((one) => !elsewhereSaid.includes(one));
    expect(given.length).toBeGreaterThan(60);
    expect([...new Set([...given, ...OWN])].sort()).toEqual([...new Set<string>(codes)].sort());
  });

  it("read as they do everywhere, and save the page a good part of them", () => {
    const weight = (words: object) => new TextEncoder().encode(JSON.stringify(words)).length;
    for (const messages of [en, am]) {
      const t = withErrors(messages, codes);
      for (const one of codes) expect(apiErrorText(t, one), one).toBe(messages.apiErrors[one]);
      expect(weight(t.apiErrors)).toBeLessThan(weight(messages.apiErrors) * 0.6);
      expect({ ...t, apiErrors: null }).toEqual({ ...messages, apiErrors: null });
    }
  });

  it("belong to forms that ask only those parts, and to every word a page names itself", () => {
    for (const page of pages) {
      const source = readFileSync(join(SRC, page), "utf8");
      expect(source, page).toContain("withErrors(");
      const parts = [source, ...[...drawn(page)].map((part) => readFileSync(join(SRC, part), "utf8"))];
      for (const part of parts) {
        // What the server reads for the page (`api.GET`) answers no form; signing out has words of its own.
        for (const [, path] of part.matchAll(/(?<!api\.GET\()["`]\/api\/v1\/([^"`]*)["`]/g)) if (path !== "auth/sign-out" && !elsewhere?.test(path!)) expect(path, page).toMatch(routes);
        for (const [, one] of part.matchAll(/apiErrors\.([a-z_]+)/g)) expect(codes as readonly string[], page).toContain(one);
      }
    }
  });
});
