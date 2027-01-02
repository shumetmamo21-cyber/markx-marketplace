import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { AFTER_CHECKOUT_ERRORS, CHECKOUT_ERRORS, checkoutErrors, guestErrors, NOT_FOR_A_GUEST } from "./checkout-errors";
import { apiErrorText } from "./i18n";

// D-153: checkout is nearly full, and links to the rules of MarkX stand at its foot once they
// are published. So it carries the refusals it can get and no others. One that is missing
// would read "Something went wrong": the list is held to the API's own code (as D-124, D-150).

const API = fileURLToPath(new URL("../../../api/markx/", import.meta.url));
/** What happens with goods that came (D-176) begins long after checkout; where a shop sends, and which
 * towns are on the list, is said on pages of their own (D-180), and so is what sizes a product has (D-209). */
const LATER = ["settling.py", "problem_router.py", "shops.py", "places_desk.py", "sizes.py"];
/** And so do paying for something digital, the talk, whether it came, a file, and a shop's own listing
 * (D-204). `tests/unit/test_d204_the_words_of_refusals.py` follows the calls of the API itself. */
const AFTER = ["talk.py", "received.py", "aftercare.py", "paying.py", "digital.py", "listings.py"];
const python = (folder: string, without = [...LATER, ...AFTER]) => readdirSync(join(API, folder)).filter((file) => file.endsWith(".py") && !without.includes(file)).map((file) => readFileSync(join(API, folder, file), "utf8"));
/** All that a checkout runs through: orders with their prices, delivery, money and the item
 * itself; the person, their address and the checks on any request. */
const SOURCES = [
  ...["orders", "core", "delivery", "offers", "payments"].flatMap((folder) => python(folder)),
  ...["accounts/deps.py", "accounts/service.py", "catalog/selectors.py", "catalog/visibility.py", "trust/conflict.py"].map((file) => readFileSync(join(API, file), "utf8")),
].join("\n");
const OWN = ["network_unavailable", "server_unavailable", "unknown"];

describe("the refusals checkout gets", () => {
  it("are those its part of the API can give, and no others", () => {
    const given = Object.keys(en.apiErrors).filter((code) => SOURCES.includes(`"${code}"`));
    expect(given).toEqual(expect.arrayContaining(["price_changed", "out_of_stock", "too_many_open_orders", "phone_invalid", "bot_check_failed"]));
    expect([...new Set([...given, ...OWN])].sort()).toEqual([...CHECKOUT_ERRORS].sort());
    // And what comes after it is the rest of the same folders: nothing is lost between the two lists.
    const all = ["orders", "core", "delivery", "offers", "payments"].flatMap((folder) => python(folder, LATER)).join("\n");
    const later = Object.keys(en.apiErrors).filter((code) => all.includes(`"${code}"`) && !SOURCES.includes(`"${code}"`));
    expect(later.sort()).toEqual([...AFTER_CHECKOUT_ERRORS].sort());
  });

  it("leave out only what no route of checkout calls", () => {
    const routes = readFileSync(join(API, "orders", "router.py"), "utf8");
    expect(routes).toContain('"/checkout"');
    expect(routes).not.toMatch(/import[^\n]*settling|settling\.|problem_router/);
    for (const part of ["orders/router.py", "orders/service.py"]) expect(readFileSync(join(API, part), "utf8"), part).not.toMatch(/delivery import[^\n]*(?:shops|places_desk)|places_desk\./);
  });

  it("read as they do everywhere, and are fewer than half", () => {
    for (const messages of [en, am]) for (const code of CHECKOUT_ERRORS) expect(apiErrorText({ apiErrors: checkoutErrors(messages) }, code), code).toBe(messages.apiErrors[code]);
    const weight = (words: object) => new TextEncoder().encode(JSON.stringify(words)).length;
    expect(weight(checkoutErrors(am))).toBeLessThan(weight(am.apiErrors) * 0.5);
  });

  it("without an account are these, without what only somebody signed in, a shop or staff can meet (D-213)", () => {
    for (const messages of [en, am]) {
      const there = guestErrors(messages);
      expect(Object.keys(there).sort()).toEqual(CHECKOUT_ERRORS.filter((code) => !(NOT_FOR_A_GUEST as readonly string[]).includes(code)).sort());
      for (const code of Object.keys(there)) expect(apiErrorText({ apiErrors: there }, code), code).toBe(messages.apiErrors[code as keyof typeof messages.apiErrors]);
    }
    // What a guest's page has to say stays, also what the API says in another way than by raising it there.
    expect(Object.keys(guestErrors(en))).toEqual(expect.arrayContaining([...OWN, "price_changed", "out_of_stock", "phone_invalid", "bot_check_failed", "rate_limited", "validation_failed", "unconfirmed_network_limit", "town_unknown", "permission_denied", "storage_unavailable"]));
  });

  it("belong to forms that ask only that part of the API", () => {
    const asked = ["Checkout", "GuestCheckout", "CheckoutParts", "NewAddress"].flatMap((file) =>
      [...readFileSync(fileURLToPath(new URL(`../components/${file}.tsx`, import.meta.url)), "utf8").matchAll(/"\/api\/v1\/([^"]*)"/g)].map(([, path]) => path!));
    expect([...new Set(asked)].sort()).toEqual(["checkout", "checkout/guest", "checkout/guest/again", "checkout/guest/quote", "checkout/quote", "me", "me/addresses"]);
  });
});
