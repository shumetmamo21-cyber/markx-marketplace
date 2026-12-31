import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import am from "../../../messages/am.json";
import en from "../../../messages/en.json";
import { AddOfferForm } from "./SellerForms";

vi.mock("next/navigation", async (original) => ({ ...(await original<object>()), useRouter: () => ({}), usePathname: () => "/en/seller", useSearchParams: () => new URLSearchParams() }));

const form = (lang: "en" | "am", labels: string[]) => {
  const t = lang === "am" ? am : en;
  return renderToStaticMarkup(
    createElement(AddOfferForm, {
      lang, sellerId: "s", product: "Infinix Hot 40i", variants: labels.map((label, i) => ({ id: `v${i}`, label })), defaultLowStock: 3,
      said: { sends_to: [], pickup: true } as never, t: t as never, conditions: t.condition,
    }),
  );
};

// D-200: a shop is not asked for the only version there is, and still reads which one it offers.
describe.each(["en", "am"] as const)("Add an offer (%s)", (lang) => {
  it("asks for no version where there is one, and says which it is", () => {
    const html = form(lang, ["Black · 128 GB"]);
    expect(html).not.toContain('<select name="variant_id"');
    expect(html).toContain('<input type="hidden" name="variant_id" value="v0"/>');
    expect(html).toMatch(lang === "am" ? /ዓይነት፦<\/span> Black · 128 GB/ : /Version:<\/span> Black · 128 GB/);
  });

  it("asks where there are two, and says nothing of one without a name", () => {
    expect(form(lang, ["64 GB", "128 GB"])).toContain('<select name="variant_id"');
    expect(form(lang, [""])).not.toContain(lang === "am" ? "ዓይነት፦" : "Version:");
  });
});
