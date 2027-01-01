import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { SIGN_IN_ERRORS, signInErrors } from "./sign-in-errors";

// D-205: the pages for signing in have the words of every refusal that they can meet, and no others. A
// refusal that is missing would read "Something went wrong", so the list is held to the API's own code.

const API = fileURLToPath(new URL("../../../api/markx/", import.meta.url));
/** These stand on pages of their own, which have every word. */
const ELSEWHERE = ["google_sign_in.py", "data_requests.py", "telegram_removal.py"];
const source = ["accounts", "core", "core/turns", "inside", "rules"]
  .flatMap((folder) => readdirSync(join(API, folder)).filter((file) => file.endsWith(".py") && !ELSEWHERE.includes(file)).map((file) => readFileSync(join(API, folder, file), "utf8")))
  .join("\n");

it("the pages for signing in have the words of every refusal that they can meet, and no others", () => {
  const given = Object.keys(en.apiErrors).filter((code) => source.includes(`"${code}"`));
  expect(given.length).toBeGreaterThan(70);
  expect([...SIGN_IN_ERRORS].sort()).toEqual([...new Set([...given, "network_unavailable", "server_unavailable", "unknown", "google_sign_in_unavailable"])].sort());
  for (const messages of [en, am]) for (const words of Object.values(signInErrors(messages))) expect(words).toMatch(/\S/);
});

it("and both pages take them from there", () => {
  for (const page of ["sign-in", "register"]) {
    const text = readFileSync(fileURLToPath(new URL(`../app/%5Blang%5D/(shop)/${page}/page.tsx`, import.meta.url)), "utf8");
    expect(text, page).not.toMatch(/apiErrors: t\.apiErrors/);
    expect(text, page).toContain("signInErrors(t)");
  }
});
