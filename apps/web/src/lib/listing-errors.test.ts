import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { apiErrorText } from "./i18n";
import { LISTING_ERRORS, listingErrors } from "./listing-errors";

// The pages of a new product and of a new offer are nearly full (D-084), so their forms get only their own
// refusals. One that is missing would read "Something went wrong": the list is held to the code of the API that the form runs through.

const API = fileURLToPath(new URL("../../../api/markx/", import.meta.url));
const FILES = [
  ...["listings", "sizes", "service", "digital", "reminders", "shelf", "router"].map((name) => `offers/${name}.py`),
  "images/service.py", "images/copies.py", "accounts/deps.py", "catalog/service.py", "catalog/choices.py", "trust/conflict.py",
  ...readdirSync(`${API}core`).filter((name) => name.endsWith(".py")).map((name) => `core/${name}`),
];
/** What the browser finds out by itself: no connection, no answer, a price that cannot be read. */
const OWN = ["network_unavailable", "server_unavailable", "amount_unclear", "amount_least", "unknown"];

describe("the refusals that the form of a new product knows", () => {
  it("are all that its part of the API can give, and no others", () => {
    const source = FILES.map((file) => readFileSync(API + file, "utf8")).join("\n");
    const given = Object.keys(en.apiErrors).filter((code) => source.includes(`"${code}"`));
    expect(given).toEqual(expect.arrayContaining(["restricted_goods", "photo_required", "price_invalid", "digital_file_too_large", "rate_limited", "permission_denied", "seller_closed"]));
    expect([...new Set([...given, ...OWN])].sort()).toEqual([...LISTING_ERRORS].sort());
  });

  it("are read in both languages, and any other as every form reads it", () => {
    for (const messages of [en, am]) {
      const t = { apiErrors: listingErrors(messages) };
      for (const code of LISTING_ERRORS) expect(apiErrorText(t, code)).toBe(messages.apiErrors[code]);
      expect(apiErrorText(t, "bill_not_found")).toBe(messages.apiErrors.unknown);
    }
  });
});
