import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CheckoutProblem } from "./CheckoutParts";
import { ConfirmNumber } from "./ConfirmNumber";
import en from "../../messages/en.json";
import type { Messages } from "@/lib/i18n";

// D-208: whoever meets the limit of a whole network address is not sent away.
const words = { phone: "+251911777103", button: "Confirm my number in Telegram", waiting: "w", asking: "a", confirmed: "c", another: "x", failed: "f", place: "Place order" };
const t = en as unknown as Messages;
const problem = (more: object) => renderToStaticMarkup(createElement(CheckoutProblem, { problem: { code: "guest_network_limit", text: "Very many orders", ...more }, stuck: false, retry: () => undefined, busy: false, lang: "en", t }));

describe("a limit of strangers", () => {
  it("offers the number before anything is pressed, and places nothing by itself", () => {
    const html = renderToStaticMarkup(createElement(ConfirmNumber, { confirm: words, place: () => undefined, busy: false }));
    expect(html).toContain('data-confirm-number="ready"');
    expect(html).not.toContain("Place order");
  });
  it("leaves every other refusal as it was", () => {
    expect(problem({})).toBe(problem({ confirm: null }));
    expect(problem({})).toContain("Very many orders");
  });
});
