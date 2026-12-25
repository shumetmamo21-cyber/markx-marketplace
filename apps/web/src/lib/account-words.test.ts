import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { ACCOUNT_ERRORS, accountErrors, addressWords } from "./account-words";
import { apiErrorText } from "./i18n";

// D-124: the account page sends its forms their own words only. A refusal
// that is missing from the list would read "Something went wrong", so the
// list is held to the API's own code.

const API = fileURLToPath(new URL("../../../api/markx/", import.meta.url));
const COMPONENTS = fileURLToPath(new URL("../components/", import.meta.url));
const python = (folder: string) => readdirSync(join(API, folder)).filter((file) => file.endsWith(".py")).map((file) => readFileSync(join(API, folder, file), "utf8"));
const functionOf = (source: string, name: string) => source.slice(source.indexOf(`def ${name}(`)).split(/\n(?=def |class )/)[0]!;

/** Everything the account's routes run through: its own part of the API, the
 * checks on any request, and the photo of a gate with the check on a photo. */
const SOURCES = [
  ...python("accounts"),
  ...python("core"),
  readFileSync(join(API, "images", "gate_photos.py"), "utf8"),
  ...["private_photo", "_check_size"].map((name) => functionOf(readFileSync(join(API, "images", "service.py"), "utf8"), name)),
].join("\n");
/** Of these only the staff area asks, though they lie in the same files (D-153): a person's
 * own account never comes back with their refusals. The test below sees to it that no route of
 * the account calls one. */
const STAFFS_OWN = ["issue_recovery_code", "approve_recovery_code", "find_account", "_waiting_code", "_refusal", "_waiting_for_staff", "check", "approve", "stop", "_open_request", "answer", "close"];
/** And these belong to making an account and to signing in by SMS, with Telegram and as
 * staff, on pages of their own. */
const SIGNING_IN = ["request_login_code", "verify_login_code", "_otp_slow_down", "_spend_sms_budget", "_refuse_while_sms_is_off", "refuse_locked_staff", "_staff_failure", "staff_sign_in", "staff_step_up", "register", "telegram_sign_in", "_no_choice_waiting", "_busy", "require_available"];
const own = (name: string) => functionOf(STAFF_FILES, name);
const STAFF_FILES = ["passwords", "telegram_removal", "data_requests", "telegram_sign_in", "service"].map((file) => readFileSync(join(API, "accounts", `${file}.py`), "utf8")).join("\ndef a_file_ends_here(");
const ACCOUNTS_OWN = [...[...STAFFS_OWN, ...SIGNING_IN].map(own), functionOf(readFileSync(join(API, "accounts", "schemas.py"), "utf8").replace("class AccountLookupOut(", "def AccountLookupOut("), "AccountLookupOut")]
  .reduce((all, part) => all.replace(part.replace("def AccountLookupOut(", "class AccountLookupOut("), ""), SOURCES);
/** What the browser finds out by itself: no connection, no answer. */
const OWN = ["network_unavailable", "server_unavailable"];

describe("the words the account's forms get", () => {
  it("are those of every refusal the account's part of the API can give, and no others", () => {
    const given = Object.keys(en.apiErrors).filter((code) => ACCOUNTS_OWN.includes(`"${code}"`));
    expect(given).toEqual(expect.arrayContaining(["image_too_large", "too_many_addresses", "phone_invalid", "current_password_wrong", "rate_limited"]));
    expect([...new Set([...given, ...OWN, "unknown"])].sort()).toEqual([...ACCOUNT_ERRORS].sort());
  });

  it("leave out only what the staff area alone can come back with", () => {
    const routes = readFileSync(join(API, "accounts", "router.py"), "utf8");
    for (const name of STAFFS_OWN) {
      expect(own(name), name).toMatch(new RegExp(`^def ${name}\\(`));
      expect(routes, name).not.toMatch(new RegExp(`(?:passwords|telegram_removal|data_requests)\\.${name}\\(`));
    }
    for (const name of SIGNING_IN) expect(own(name), name).toMatch(new RegExp(`^def ${name}\\(`));
    // No form of the account signs anybody in that way.
    for (const file of ["AccountForms", "EmailSettings", "NewAddress", "TelegramConnection", "TelegramOff"]) expect(readFileSync(join(COMPONENTS, `${file}.tsx`), "utf8"), file).not.toMatch(/auth\/(?:otp|staff|telegram|email\/register)/);
    const left = Object.keys(en.apiErrors).filter((code) => SOURCES.includes(`"${code}"`) && !ACCOUNTS_OWN.includes(`"${code}"`));
    expect(left.length).toBeGreaterThan(8);
    expect(left.filter((code) => !/^(?:recovery|data_request|telegram_removal|telegram_sign_in|telegram_choice|telegram_not_linked|already_signed_in|registrations|staff|account|otp|sms|number)/.test(code))).toEqual([]);
  });

  it("read as they do everywhere, in both languages; any other refusal reads as the general line", () => {
    for (const messages of [en, am]) {
      const t = { apiErrors: accountErrors(messages) };
      for (const code of ACCOUNT_ERRORS) expect(apiErrorText(t, code), code).toBe(messages.apiErrors[code]);
      expect(apiErrorText(t, "bill_already_paid")).toBe(messages.apiErrors.unknown);
      expect(Object.values(addressWords(messages.checkout)).every((words) => words.trim())).toBe(true);
    }
  });

  it("belong to forms that ask only the account's part of the API", () => {
    // The files of the forms the page hands these words to.
    for (const file of ["AccountForms", "EmailSettings", "NewAddress", "TelegramConnection"]) {
      const asked = [...readFileSync(join(COMPONENTS, `${file}.tsx`), "utf8").matchAll(/"\/api\/v1\/([^"]*)"|`\/api\/v1\/([^`]*)`/g)].map((found) => (found[1] ?? found[2])!);
      expect(asked.length, file).toBeGreaterThan(0);
      for (const path of asked) expect(path, file).toMatch(/^(me|auth)(\/|$)/);
      for (const path of asked) expect(path, file).not.toMatch(/^me\/(orders|reviews)/);
    }
  });

  it("are far fewer than all of them: the page stays within its weight", () => {
    const weight = (words: object) => new TextEncoder().encode(JSON.stringify(words)).length;
    expect(weight(accountErrors(am))).toBeLessThan(weight(am.apiErrors) * 0.4);
  });
});
