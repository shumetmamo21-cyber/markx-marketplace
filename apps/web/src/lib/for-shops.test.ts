// D-211: one link for shop owners. It opens the application inside Telegram, or on the site as long as the bot is
// not prepared for it.
import { expect, it } from "vitest";

import { linkForShops } from "./for-shops";
import { whereItLeads } from "./inside";

it("leads to the application, in its language, wherever it opens", () => {
  for (const lang of ["am", "en"] as const) {
    expect(linkForShops("https://markx.example", lang, null)).toBe(`https://markx.example/${lang}/seller`);
    const inside = new URL(linkForShops("https://markx.example", lang, "the_bot"));
    expect(inside.origin + inside.pathname).toBe("https://t.me/the_bot");
    expect(whereItLeads(inside.searchParams.get("startapp"))).toBe(`/${lang}/seller`);
  }
});
