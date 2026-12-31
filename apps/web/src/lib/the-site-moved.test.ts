import { afterEach, describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { named } from "./brand";
import { apiErrorText } from "./i18n";

const page = globalThis as { document?: unknown };

describe("a page that was open while the site moved to its own name (D-201)", () => {
  afterEach(() => { delete page.document; });

  it("says so everywhere, also where a part has only its own share of the errors", () => {
    for (const [lang, messages] of [["en", en], ["am", am]] as const) {
      page.document = { documentElement: { lang } };
      const said = apiErrorText({ apiErrors: { unknown: "try again" } }, "site_moved");
      // One wording: that of the messages, which the readers of the Amharic see as well.
      expect(said).toBe(named(messages).apiErrors.site_moved);
      expect(apiErrorText({ apiErrors: { unknown: "try again" } }, "another_one")).toBe("try again");
    }
  });
});
