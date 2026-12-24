import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { apiErrorText } from "./i18n";
import { REVIEW_ERRORS, reviewErrors } from "./review-words";

// D-150: a page with the form for a review sends along the refusals that form can get, and
// not all of MarkX's: an order's page is nearly full. One that is missing would read
// "Something went wrong", so the list is held to the API's own code (as D-124).

const API = fileURLToPath(new URL("../../../api/markx/", import.meta.url));
const python = (folder: string) => readdirSync(join(API, folder)).filter((file) => file.endsWith(".py")).map((file) => readFileSync(join(API, folder, file), "utf8"));
/** The reviews' own part of the API, and the checks on any request of a signed-in person. */
const SOURCES = [...python("reviews"), ...python("core"), readFileSync(join(API, "accounts", "deps.py"), "utf8")].join("\n");
const OWN = ["network_unavailable", "server_unavailable", "unknown"];

describe("the refusals the form for a review gets", () => {
  it("are those its part of the API can give, and no others", () => {
    const given = Object.keys(en.apiErrors).filter((code) => SOURCES.includes(`"${code}"`));
    expect(given).toEqual(expect.arrayContaining(["review_window_closed", "own_store_review", "rate_limited", "not_authenticated"]));
    expect([...new Set([...given, ...OWN])].sort()).toEqual([...REVIEW_ERRORS].sort());
  });

  it("read as they do everywhere, and are few", () => {
    for (const messages of [en, am]) for (const code of REVIEW_ERRORS) expect(apiErrorText({ apiErrors: reviewErrors(messages) }, code), code).toBe(messages.apiErrors[code]);
    const weight = (words: object) => new TextEncoder().encode(JSON.stringify(words)).length;
    expect(weight(reviewErrors(am))).toBeLessThan(weight(am.apiErrors) * 0.2);
  });

  it("belong to a form that asks only that part of the API", () => {
    const form = readFileSync(fileURLToPath(new URL("../components/ReviewForm.tsx", import.meta.url)), "utf8");
    const asked = [...form.matchAll(/"\/api\/v1\/([^"]*)"/g)].map(([, path]) => path!);
    expect(asked.sort()).toEqual(["me/orders/{order_id}/items/{item_id}/review", "me/reviews/{review_id}"]);
  });
});
