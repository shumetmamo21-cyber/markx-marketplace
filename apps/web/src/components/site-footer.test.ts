// The foot of every page (D-179): what people look for there, in four groups. Every link leads
// to a page, or to a place on one, and nothing is named that MarkX does not have.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { guideSteps, helpAnswers, helpGroups } from "@/lib/guide";
import type { Messages } from "@/lib/i18n";
import { hasPage } from "@/lib/pages";
import type { PublishedRule } from "@/lib/published-rules";

vi.mock("next/navigation", () => ({ usePathname: () => "/en/cart", useSearchParams: () => new URLSearchParams("a=1") }));

import { SiteFooter } from "./SiteFooter";
import { BRAND } from "@/lib/brand";

const texts = { en: en as unknown as Messages, am: am as unknown as Messages };
const draw = (lang: "en" | "am", rules: { kind: string }[] = []) => renderToStaticMarkup(createElement(SiteFooter, { t: texts[lang], lang, rules: rules as PublishedRule[] }));
const links = (html: string) => [...html.matchAll(/<a [^>]*href="([^"]+)"[^>]*>(?:<span[^>]*>)?([^<]+)/g)].map(([, href, words]) => [words, href]);

describe("the foot of every page", () => {
  it("has the four groups of the founder, each link with its own page", () => {
    const html = draw("en");
    expect([...html.matchAll(/<h2 [^>]*>([^<]+)/g)].map(([, words]) => words)).toEqual(["Buy", "Your orders", "Sell", `${BRAND}`]);
    expect(links(html)).toEqual([
      ["All products", "/en/search"], ["Categories", "/en/categories"], ["Newly added", "/en/search?sort=newest"], ["Ask for a product", "/en/ask"],
      ["Find my order", "/en/lost-order"], ["Delivery and payment", "/en/help#delivery-and-payment"], ["Returns and problems", "/en/help#returns-and-problems"],
      ["Open a shop", "/en/seller"], ["How selling works", "/en/selling"], ["What it costs", "/en/selling#fee"],
      ["Help and contact", "/en/help"], ["አማርኛ", "/am/cart?a=1"],
    ]);
    // The same in Amharic, and each word is an Amharic one.
    expect(links(draw("am")).map(([, href]) => href)).toEqual(links(html).map(([, href]) => href?.replace("/en", "/am").replace("/am/cart", "/en/cart")));
    expect(links(draw("am")).slice(0, -1).filter(([words]) => /[a-z]/i.test(words!))).toEqual([]);
  });
  it("names the rules once they are published, and not before", () => {
    expect(draw("en")).not.toContain("/rules/");
    expect(links(draw("en", [{ kind: "buyers" }, { kind: "privacy" }])).filter(([, href]) => href?.includes("/rules/"))).toEqual([[en.rules.names.buyers, "/en/rules/buyers"], [en.rules.names.privacy, "/en/rules/privacy"]]);
  });
  it("leads only to what is there: a page, and on it the place that the link names", () => {
    const rules = { price_warning_days: [], fee_rate_bps: 300, bill_due_days: 1 } as unknown as Parameters<typeof guideSteps>[2];
    const places = {
      help: helpGroups(texts.en, helpAnswers(texts.en, "en", rules)).map((group) => group.id),
      selling: guideSteps(texts.en, "en", rules).map((step) => step.id),
    } as Record<string, string[]>;
    for (const [, href] of links(draw("en"))) {
      const { pathname, hash } = new URL(href!, "https://markx.example");
      const [, , page = ""] = pathname.split("/");
      expect(hasPage(page), href).toBe(true);
      if (hash) expect(places[page], href).toContain(hash.slice(1));
    }
  });
  it(`speaks of no lite mode, no prices that are compared, and nothing that ${BRAND} does not have`, () => {
    for (const lang of ["en", "am"] as const) {
      expect(draw(lang)).not.toMatch(/lite|compar|ወዳድ|never sold|app store|google play|facebook|instagram|tiktok|visa/i);
      expect(draw(lang)).toContain(texts[lang].footer.everywhere);
    }
  });
});

describe(`${BRAND} is a marketplace, not a page that compares prices (D-179)`, () => {
  it("says so nowhere, in either language", () => {
    const all = (value: unknown): string[] => (typeof value === "string" ? [value] : Object.values(value as object).flatMap(all));
    expect(all(en).filter((words) => /compar|price board|lite mode/i.test(words))).toEqual([]);
    expect(all(am).filter((words) => /ወዳድ|ነጻጽ|የዋጋ ሰሌዳ|ቀላል ሁነታ/.test(words))).toEqual([]);
    for (const [t, all, everywhere] of [[en, /everything/i, /all over Ethiopia/], [am, /ሁሉም ነገር/, /ከመላው ኢትዮጵያ/]] as const) {
      for (const words of [t.brand.tagline, t.meta.title]) { expect(words).toMatch(all); expect(words).toMatch(everywhere); }
      expect(t.meta.description).toMatch(everywhere);
    }
  });
});
