import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { mayChangeApplication, openShop, whyNot } from "./shops";
import { BRAND } from "@/lib/brand";

// D-124: which shop a person works in, and which of its screens open.

const shop = (seller_id: string, status: string, ...capabilities: string[]) => ({ seller_id, status, capabilities });

describe("the shop a person works in", () => {
  it(`is the first that is not closed: an application ${BRAND} refused is a closed one`, () => {
    const [closed, applied, active] = [shop("a", "closed"), shop("b", "applied"), shop("c", "active")];
    expect(openShop([closed, applied, active])).toBe(applied);
    expect(openShop([active, closed])).toBe(active);
    // A suspended one is still theirs: they ask MarkX, and do not open another.
    expect(openShop([shop("d", "suspended")])).toBeDefined();
    expect(openShop([closed])).toBeUndefined();
    expect(openShop([])).toBeUndefined();
  });
});

describe("an application", () => {
  it(`may be changed until it is sent, and again when ${BRAND} asks for documents`, () => {
    expect(["draft", "pending", "needs_documents", "approved", "rejected"].filter(mayChangeApplication)).toEqual(["draft", "needs_documents"]);
    // As the API has it.
    const service = readFileSync(fileURLToPath(new URL("../../../api/markx/sellers/service.py", import.meta.url)), "utf8");
    expect(service).toMatch(/_EDITABLE_REVIEW_STATES = \(ReviewState\.DRAFT, ReviewState\.NEEDS_DOCUMENTS\)/);
  });
});

describe("a screen of a shop", () => {
  const mine = [shop("a", "active", "manage_offers"), shop("b", "suspended", "manage_offers"), shop("c", "active", "handle_orders")];
  it("opens for a role that may use it, in that shop and in no other", () => {
    expect(whyNot(mine, "a", "manage_offers", false)).toBeNull();
    expect(whyNot(mine, "c", "manage_offers", false)).toBe("permission_denied");
    expect(whyNot(mine, "somebody else's", "manage_offers", false)).toBe("permission_denied");
    expect(whyNot([], "a", "manage_offers", false)).toBe("permission_denied");
  });
  it("that only a trading shop may use opens only while the shop is active", () => {
    expect(whyNot(mine, "a", "manage_offers", true)).toBeNull();
    expect(whyNot(mine, "b", "manage_offers", true)).toBe("seller_not_active");
    expect(whyNot(mine, "b", "manage_offers", false)).toBeNull();
    // The role comes first: what someone may not do is not promised to them for later.
    expect(whyNot(mine, "b", "edit_store", true)).toBe("permission_denied");
  });
});
