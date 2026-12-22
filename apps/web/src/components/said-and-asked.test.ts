// D-124: what a page says once after an action, and what it asks before one
// that cannot be taken back, drawn without a browser. What the keyboard and a
// second tap do is checked in the browser (e2e/account-and-seller-centre.mjs).
import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import { isTyped } from "../lib/forms";
import { justDone, tellNextPage } from "../lib/next-page";
import { AskFirst } from "./AskFirst";
import { GoOn } from "./CheckoutParts";
import { DoneLine } from "./DoneLine";
import { JustDone } from "./JustDone";
import { NeedsScript } from "./NeedsScript";
import { Notices, useSay } from "./Notices";

const draw = (element: ReactNode) => renderToStaticMarkup(element).replaceAll("&#x27;", "'");

describe("what an action has led to", () => {
  afterEach(() => tellNextPage(null));
  const line = (what: string, words = en.seller.offerAdded) => draw(createElement(JustDone, { what, words }));

  it("is said on the page it leads to, with the name of what it was done to", () => {
    expect(line("offer-added")).toBe("");
    tellNextPage("offer-added", "Galaxy A16");
    expect(line("offer-added")).toMatch(/^<p [^>]*role="status"[^>]*>Offer added: Galaxy A16<\/p>$/);
    // Not on another page, and nothing once it was told.
    expect(line("placed-1")).toBe("");
    tellNextPage(null);
    expect(line("offer-added")).toBe("");
  });
  it("needs no name", () => {
    tellNextPage("placed-1");
    expect(justDone("placed-1")).toBe("");
    expect(line("placed-1", "Your order is placed.")).toContain(">Your order is placed.</p>");
    expect(justDone("placed-2")).toBeNull();
  });
  it("is a line the keyboard and a screen reader can stand on, and there is none before anything was said", () => {
    expect(draw(createElement(DoneLine, { words: "Saved." }))).toMatch(/<p tabindex="-1" role="status"[^>]*>Saved\.<\/p>/i);
    expect(draw(createElement(Notices, { head: "HEAD" }, "LIST"))).toBe("HEADLIST");
  });
  it("is said by the list around it where there is one", () => {
    const seen: (string | null)[] = [];
    const Inside = () => {
      seen.push(typeof useSay());
      return null;
    };
    draw(createElement(Notices, null, createElement(Inside)));
    draw(createElement(Inside));
    // Without a list the form says it itself (`null` is an "object").
    expect(seen).toEqual(["function", "object"]);
  });
});

describe("a step that cannot be taken back", () => {
  const asked = (busy: boolean) => draw(createElement(AskFirst, { ask: "End this listing?", yes: "End it", no: "Keep it", busy, onYes: () => undefined, onNo: () => undefined }));
  const button = (html: string, words: string) => new RegExp(`<button ([^>]*)>${words}</button>`).exec(html)?.[1] ?? "";

  it("is asked first, and a second tap meant for the button before it never answers yes", () => {
    const html = asked(false);
    expect(html).toContain("End this listing?");
    expect(button(html, "End it")).toContain('disabled=""');
    expect(button(html, "End it")).toContain("data-cancel-yes");
    expect(button(html, "Keep it")).not.toContain('disabled=""');
    expect(button(asked(true), "Keep it")).toContain('disabled=""');
  });
  it("starts no way on that has only just come, either", () => {
    const next = draw(createElement(GoOn, { busy: false, onClick: () => undefined, className: "" }, "Review"));
    expect(next).toMatch(/<button [^>]*disabled=""[^>]*>Review<\/button>/);
  });
});

describe("a browser without JavaScript", () => {
  it("is told so where nothing works without it, and no other browser is", () => {
    const html = draw(createElement(NeedsScript, { words: en.cart.needsScript }));
    expect(html).toMatch(/^<noscript>.*<\/noscript>$/);
    expect(html).toContain(en.cart.needsScript);
  });
});

describe("words typed into a form", () => {
  afterEach(() => void vi.unstubAllGlobals());
  it("count from the first letter, and an empty form or one of blanks does not", () => {
    vi.stubGlobal("FormData", class { constructor(private readonly form: string[]) {} values() { return this.form.values(); } });
    const typed = (...fields: string[]) => isTyped(fields as unknown as HTMLFormElement);
    expect(typed("", "", "")).toBe(false);
    expect(typed("", "  ", "")).toBe(false);
    expect(typed("", "", "B")).toBe(true);
    expect(typed()).toBe(false);
  });
});
