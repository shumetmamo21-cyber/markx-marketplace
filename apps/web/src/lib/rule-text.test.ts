// The rules of MarkX, in the founder's own words (D-153): how a text written on a phone is
// read, and what each page says before and after one is published. Every test here fails on
// the code before D-153.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { RuleText } from "../components/RuleText";
import { SiteFooter } from "../components/SiteFooter";
import { blocks, coming, gapsIn, pieces, RULE_KINDS, withSign } from "./rule-text";
import { apiErrorText } from "./i18n";
import { acceptErrors, editorWords } from "./rule-words";
import { BRAND, named } from "@/lib/brand";

vi.mock("server-only", () => ({}));
let published: { kind: string; version: number; holds_from: string; published_at: string; holds: boolean; state: "holds" | "coming" }[] = [];
vi.mock("./api/server", () => ({ serverApi: async () => ({ GET: async () => ({ data: published }) }) }));
vi.mock("react", async (original) => ({ ...(await original<object>()), cache: (call: unknown) => call }));

const API = fileURLToPath(new URL("../../../api/markx/rules/", import.meta.url));
const text = (html: string) => html.replace(/<[^>]+>/g, "");
const one = (kind: string, version = 1, holds = true) => ({ kind, version, holds, state: holds ? "holds" as const : "coming" as const, holds_from: "2027-01-04", published_at: "2027-01-01T08:00:00Z" });

beforeEach(() => {
  published = [];
});

describe("a text written on a phone", () => {
  it("has headings, paragraphs, lists and bold words", () => {
    expect(blocks("# Who sells\nThe **shop** sells.\r\n\n- One\n\n- Two\n• Three\n##Two\nEnd")).toEqual([
      { kind: "heading", words: [{ text: "Who sells" }] },
      { kind: "text", words: [{ text: "The " }, { text: "shop", as: "bold" }, { text: " sells." }] },
      { kind: "list", items: [[{ text: "One" }], [{ text: "Two" }], [{ text: "Three" }]] },
      { kind: "heading", words: [{ text: "Two" }] },
      { kind: "text", words: [{ text: "End" }] },
    ]);
    // A number that begins with a minus, and a lone star, are what they are.
    expect(blocks("-5 birr\n2 * 3")).toEqual([{ kind: "text", words: [{ text: "-5 birr" }] }, { kind: "text", words: [{ text: "2 * 3" }] }]);
    expect(blocks(" \n\n")).toEqual([]);
  });

  it("shows whatever is typed as words, never as a page's own code", () => {
    const html = renderToStaticMarkup(createElement(RuleText, { body: "# <b>x</b>\n<img src=x onerror=alert(1)>\n- <script>1</script>" }));
    expect(html).not.toMatch(/<img|<script|<b>/);
    expect(text(html)).toContain("&lt;script&gt;1&lt;/script&gt;");
  });

  it("marks each gap for the lawyer, in both languages, and counts them as the API does", () => {
    const body = "Yes. [FOR THE LAWYER: which law] And [ for the  lawyer ]\n[ለጠበቃው፦ የትኛው ሕግ]";
    expect(gapsIn(body)).toBe(3);
    expect(pieces("Yes. [FOR THE LAWYER: which law] And").map((piece) => piece.as)).toEqual([undefined, "gap", undefined]);
    for (const file of readdirSync(join(API, "drafts"))) {
      const draft = named(readFileSync(join(API, "drafts", file), "utf8"));
      const html = renderToStaticMarkup(createElement(RuleText, { body: draft }));
      expect(html.match(/<mark/g)?.length, file).toBe(gapsIn(draft));
      expect(html.match(/<h2/g)?.length, file).toBe(draft.match(/^# /gm)?.length);
      expect(html, file).not.toMatch(/\*\*|>[#-] /);
    }
  });

  it("gets a sign in front of the line one stands in, and loses it with the same button", () => {
    const made = withSign("One\nTwo\nThree", 5, 5, "# ");
    expect(made.body).toBe("One\n# Two\nThree");
    expect(withSign(made.body, 5, 5, "- ").body).toBe("One\n- Two\nThree");
    expect(withSign(made.body, 5, 5, "# ").body).toBe("One\nTwo\nThree");
    expect(withSign("One\nTwo\n\nThree", 0, 12, "- ").body).toBe("- One\n- Two\n\n- Three");
    expect(withSign("", 0, 0, "- ")).toEqual({ body: "- ", from: 0, to: 2 });
  });

  it("knows the version that comes next", () => {
    const version = (number: number, state: "holds" | "coming" | "held" | "replaced") => ({ version: number, state, holds_from: "2027-01-04" });
    expect(coming([version(2, "holds"), version(1, "held")])).toBeNull();
    expect(coming([version(4, "coming"), version(3, "coming"), version(2, "holds"), version(1, "held")])?.version).toBe(3);
    // Corrected before its day: nobody is led to the one that never holds.
    expect(coming([version(4, "coming"), version(3, "replaced"), version(2, "holds")])?.version).toBe(4);
    expect(coming([version(1, "coming")])?.version).toBe(1);
    expect(coming([])).toBeNull();
  });
});

describe("the links", () => {
  const foot = async (lang: "en" | "am") => {
    const { publishedRules } = await import("./published-rules");
    return renderToStaticMarkup(createElement(SiteFooter, { t: lang === "am" ? am : en, lang, rules: await publishedRules() }));
  };

  it("stand at the foot of the pages only once a text is published", async () => {
    expect(await foot("en")).not.toContain("/rules/");
    published = RULE_KINDS.map((kind) => one(kind));
    for (const lang of ["en", "am"] as const) {
      const html = await foot(lang);
      for (const kind of RULE_KINDS) expect(html).toMatch(new RegExp(`href="/${lang}/rules/${kind}"[^>]*>${(lang === "am" ? am : en).rules.names[kind]}<`));
    }
  });

  it("stand in one sentence for whoever makes an account, with the versions it shows", async () => {
    const { rulesShown } = await import("../components/RulesSentence");
    const said = async (lang: "en" | "am") => {
      const { rules, rulesSeen } = await rulesShown(lang, { rules: (lang === "am" ? am : en).rules });
      return { html: renderToStaticMarkup(createElement("div", null, rules)), rulesSeen };
    };
    expect(await said("en")).toEqual({ html: "<div></div>", rulesSeen: {} });
    // Its day has not come, or it is about something else: nobody is asked.
    published = [one("buyers", 1, false), one("shops"), one("returns")];
    expect(await said("en")).toEqual({ html: "<div></div>", rulesSeen: {} });
    published = [one("buyers", 3), one("privacy", 2)];
    const both = await said("en");
    expect(both.rulesSeen).toEqual({ buyers: 3, privacy: 2 });
    expect(text(both.html)).toBe(`By making an account you accept the Terms for buyers; the Privacy notice says which data ${BRAND} keeps.`);
    expect(both.html.match(/href="[^"]*"/g)).toEqual(['href="/en/rules/buyers"', 'href="/en/rules/privacy"']);
    expect(text((await said("am")).html)).not.toMatch(/[{}]/);
    published = [one("privacy", 2)];
    expect(text((await said("en")).html)).toBe(`The Privacy notice says which data ${BRAND} keeps about you.`);
  });
});

describe("the words", () => {
  it("name every refusal of writing and publishing that the API has", () => {
    const code = ["service.py", "router.py"].map((file) => readFileSync(join(API, file), "utf8")).join("\n");
    const given = [...new Set([...code.matchAll(/"(rules_[a-z_]+)"/g)].map((found) => found[1]!))].sort();
    // The other one is for whoever applies, who reads it with all the others.
    expect(given).toEqual([...Object.keys(en.rules.problems), "rules_not_accepted"].sort());
    for (const words of [en, am]) {
      const editor = editorWords(words, "privacy", { am, en });
      for (const [name, said] of Object.entries(words.rules.problems)) {
        expect(apiErrorText(editor, name), name).toBe(said);
        // No other page carries them.
        expect(words.apiErrors, name).not.toHaveProperty(name);
      }
      for (const name of ["rules_not_accepted", "markx_rules_changed"]) expect(words.apiErrors, name).toHaveProperty(name);
      expect(apiErrorText({ apiErrors: acceptErrors(words) }, "markx_rules_changed")).toBe(words.apiErrors.markx_rules_changed);
    }
  });

  it("of the editor are few, and the name of the text stands in both languages", () => {
    const words = editorWords(en, "privacy", { am, en });
    expect(words.rules.titles).toEqual({ am: am.rules.names.privacy, en: en.rules.names.privacy });
    expect(JSON.stringify(words).length).toBeLessThan(JSON.stringify(en.apiErrors).length / 5);
  });
});
