import { afterEach, describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { errorCode } from "./api/code";
import { apiErrorText } from "./i18n";

const page = globalThis as { document?: unknown };
// As the front door answers at the address of before (infra/production/nginx; its test holds the words together).
const answer = { error: { code: "site_moved", message: "", details: { en: en.apiErrors.site_moved, am: am.apiErrors.site_moved } } };

describe("a page that was open while the site moved to its own name (D-201)", () => {
  afterEach(() => { delete page.document; });

  it("says so everywhere, also where a part has only its own share of the errors", () => {
    for (const [lang, messages] of [["en", en], ["am", am]] as const) {
      page.document = { documentElement: { lang } };
      const t = { apiErrors: { unknown: "try again" } };
      expect(apiErrorText(t, errorCode(answer))).toBe(messages.apiErrors.site_moved);
      expect(apiErrorText(t, errorCode({ error: { code: "another_one" } }))).toBe("try again");
    }
  });
});
