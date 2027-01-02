import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, it } from "vitest";

import { KEPT_MS } from "./ask-again";
import { KEPT_MINUTES } from "./guest-order";
import { KEPT_HOURS } from "./listing-draft";
import { KEPT_CODES_DAYS } from "./phone/names";
import { KEPT_DAYS } from "./typed-kept";
import { BRAND, named } from "@/lib/brand";

// MarkX's first draft about privacy names everything that a browser keeps (D-192). A key or a cookie
// that nobody has written down here fails: then the draft needs a sentence more.

const API = join(process.cwd(), "../api/markx");
const draft = (lang: "en" | "am") => named(readFileSync(join(API, `rules/drafts/privacy.${lang}.md`), "utf8"));
/** The part about the browser, from its heading to the next. */
const part = (text: string, heading: string) => text.slice(text.indexOf(heading)).split("\n# ")[0]!;

function sources(dir: string, ends: RegExp): string {
  return readdirSync(dir, { recursive: true, encoding: "utf8" })
    .filter((name) => ends.test(name) && !name.includes(".test.") && !name.includes("schema.d.ts"))
    .map((name) => readFileSync(join(dir, name), "utf8"))
    .join("\n");
}

/** What is kept, and a piece of the sentence that says so. */
const SAID: Record<string, string> = {
  session: "That you are signed in: for 90 days",
  csrf: "That you are signed in: for 90 days",
  browser: "That this browser is known to you: one year",
  cart: "Your cart as a visitor: 30 days",
  hides: "That you have hidden something without an account: one year",
  lang: "Your language, and the town or the area",
  place: "Your language, and the town or the area",
  tg_sign_in: "the steps of signing in with Telegram",
  tg_app: "in whose Telegram the page is open, for at most 12 hours",
  in_tg: "that it is open there, in which of its apps, until Telegram is closed",
  markx_app: "that the page is open there, until the app or the browser is closed",
  google: "When you sign in with Google: a secret of this one sign-in",
  shell: "that the page is open there, until the app or the browser is closed",
  "markx-mine": "the number of the order, the shop and the code, so that you can see them without a network. Until you sign out",
  "markx-kept": `for an order as a guest, for at most ${KEPT_CODES_DAYS} days`,
  markx_home: "so that it asks only once: until you clear your browser",
  markx_step: "what you typed for it, for 15 minutes, in this window alone",
  markx_asked: "A question that you typed for a shop before you signed in: for half an hour",
  "markx-guest-order": "When you order as a guest: a key",
  "markx.confirm-email": `When you open a link that ${BRAND} or a shop gave you`,
  "markx.reset-password": "for example for a new password",
  "markx.invitation": "an invitation",
  "markx.keep-telegram": `When you open a link that ${BRAND} or a shop gave you`,
  "markx.new-authenticator": `When you open a link that ${BRAND} or a shop gave you`,
  "markx.rider": "or one delivery",
  markx_typed: `When somebody applies with a shop: what is typed and not sent, among it the names, the tax number, the licence number, the phone number and the address, for ${KEPT_DAYS} days`,
  markx_draft: "On the page where a shop writes a product: what is not saved yet, for one day",
  markx_rule_draft: "On the page where the super administrator writes these texts",
  reading: "the link, for at most 60 days",
  markx_reading_unsent: "your answers that did not arrive yet, until they have arrived",
};
/** A cookie of long ago, which is only taken away (D-179). */
const GONE = ["markx_lite"];

it("the draft about privacy names everything that a browser keeps", () => {
  const web = sources(join(process.cwd(), "src"), /\.tsx?$/);
  const api = sources(API, /\.py$/);
  const kept = new Set<string>();
  for (const [, name] of web.matchAll(/(?:KEY|COOKIE)\s*=\s*"(markx[\w.-]*)"/g)) kept.add(name!);
  for (const [, name] of web.matchAll(/:\s*"(markx\.[\w-]+)"/g)) kept.add(name!);
  // The cookies, by the names that they have after `__Host-` or `markx_` (D-197).
  for (const [line] of web.matchAll(/export type CookieBase = [^;]*;/g)) for (const [, name] of line.matchAll(/"(\w+)"/g)) kept.add(name!);
  for (const [line] of api.matchAll(/^Base = Literal\[[^\]]*\]/gm)) for (const [, name] of line.matchAll(/"(\w+)"/g)) kept.add(name!);
  // No cookie is set in another way than through the one place in the API.
  expect(api.match(/\.set_cookie\(/g)).toHaveLength(1);
  expect([...kept].filter((name) => !GONE.includes(name)).sort()).toEqual(Object.keys(SAID).sort());
  const said = part(draft("en"), "# What your browser keeps");
  for (const [name, sentence] of Object.entries(SAID)) expect(said, name).toContain(sentence);
  // Nothing is written into the browser under a name that this test cannot see.
  const calls = [...web.matchAll(/(?:local|session)Storage\.setItem\(([^,]+),|storage\.setItem\(([^,]+),/g)].map(([, a, b]) => (a ?? b)!);
  expect(new Set(calls)).toEqual(new Set(["KEY", "key", "ASKED_KEY", "KEYS[kind]", "STEP_KEY", "DRAFT_KEY", "RULE_DRAFT_KEY", "TYPED_KEY", "HOME_KEY"]));
});

it("and says how long as the code has it, in both languages", () => {
  expect([KEPT_DAYS, KEPT_HOURS, KEPT_MINUTES, KEPT_MS / 60_000]).toEqual([7, 24, 30, 15]);
  const en = part(draft("en"), "# What your browser keeps");
  const am = part(draft("am"), "# አሳሽዎ የሚይዘው");
  expect(en).toContain(`for ${KEPT_MINUTES} minutes, in this window alone`);
  expect(en).toContain("Never the number of the account into which the shop is paid, and never a password.");
  for (const words of ["ለግማሽ ሰዓት", "ለ7 ቀናት", "ለ30 ደቂቃዎች", "ቢበዛ ለ60 ቀናት", "እስኪደርሱ ድረስ"]) expect(am).toContain(words);
  expect(en.match(/^- /gm)?.length).toBe(am.match(/^- /gm)?.length);
});
