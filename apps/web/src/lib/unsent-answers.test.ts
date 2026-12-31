import { readFileSync } from "node:fs";

import { beforeEach, describe, expect, it, vi } from "vitest";
import { BRAND } from "@/lib/brand";

// What a reader said and MarkX does not have yet (D-157).
const PUT = vi.fn();
vi.mock("./api/browser", () => ({ browserApi: { PUT }, NETWORK_FAILED: "network_unavailable", isConnectionProblem: (code: string) => code.endsWith("_unavailable"), errorCode: (error: { error: { code: string } }) => error.error.code }));
let seen: { kept: Record<string, unknown>; onWay: Record<string, true>; failed: Record<string, string>; arrived: Record<string, unknown> };
vi.mock("react", () => ({ useSyncExternalStore: (_: unknown, now: () => typeof seen) => now() }));

const [A, B] = ["a".repeat(32), "b".repeat(32)];
const phone = new Map<string, string>();
vi.stubGlobal("localStorage", { getItem: (key: string) => phone.get(key) ?? null, setItem: (key: string, value: string) => phone.set(key, value), removeItem: (key: string) => phone.delete(key) });
const fresh = async () => {
  vi.resetModules();
  return import("./unsent-answers");
};
const broken = { error: { error: { code: "network_unavailable" } } };

beforeEach(() => {
  phone.clear();
  PUT.mockReset();
});

describe("an answer that is on its way", () => {
  it(`stays on a reader's phone until ${BRAND} has it, also when the page is closed meanwhile`, async () => {
    let one = await fresh();
    one.beginAnswers(false);
    PUT.mockResolvedValueOnce(broken);
    const sending = one.sendAnswer(false, A, { verdict: "better", better: "ጋሪ" });
    seen = one.useAnswers();
    expect(seen.onWay[A]).toBe(true);
    expect(one.leftBehind(seen as never, [])).toEqual([]);
    expect(await sending).toBe(false);
    expect(one.leftBehind(one.useAnswers(), [])).toEqual([A]);
    expect(one.leftBehind(one.useAnswers(), [A])).toEqual([]);

    one = await fresh(); // another day
    one.beginAnswers(false);
    expect(one.leftBehind(one.useAnswers(), [])).toEqual([A]);
    PUT.mockResolvedValueOnce({ data: { verdict: "better", better: "ጋሪ" } });
    await one.sendAll(false, [A]);
    seen = one.useAnswers();
    expect([seen.kept, seen.arrived[A], phone.size]).toEqual([{}, { verdict: "better", better: "ጋሪ" }, 0]);
    expect(PUT.mock.calls[1]).toEqual(["/api/v1/reading/texts/{text_hash}", { params: { path: { text_hash: A } }, body: { verdict: "better", better: "ጋሪ" } }]);
  });

  it("keeps what is only written, and never sends that by itself", async () => {
    let one = await fresh();
    one.beginAnswers(false);
    one.keepTyped(B, "ያልተ");
    one = await fresh();
    one.beginAnswers(false);
    expect(one.useAnswers().kept[B]).toEqual({ verdict: "better", better: "ያልተ", typing: true });
    expect(one.leftBehind(one.useAnswers(), [])).toEqual([]);
    await one.sendAll(false, [B]);
    expect(PUT).not.toHaveBeenCalled();
    one.keepTyped(B, null);
    expect(phone.size).toBe(0);
  });

  it("comes back when a change of it is given up, also after the page was closed", async () => {
    let one = await fresh();
    one.beginAnswers(false);
    PUT.mockResolvedValueOnce(broken);
    await one.sendAnswer(false, A, { verdict: "better", better: "ጋሪ" });
    one.keepTyped(A, "ጋሪ");
    one.keepTyped(A, "ጋሪዎ");
    expect(one.leftBehind(one.useAnswers(), [])).toEqual([]);
    one = await fresh();
    one.beginAnswers(false);
    one.keepTyped(A, null);
    seen = one.useAnswers();
    expect(seen.kept[A]).toEqual({ verdict: "better", better: "ጋሪ" });
    expect(one.leftBehind(seen as never, [])).toEqual([A]);
  });

  it(`keeps no other one waiting when ${BRAND} refuses it; without a network the rest is not tried`, async () => {
    const one = await fresh();
    one.beginAnswers(false);
    PUT.mockResolvedValue(broken);
    await one.sendAnswer(false, A, { verdict: "right", better: null });
    await one.sendAnswer(false, B, { verdict: "right", better: null });
    PUT.mockClear();
    await one.sendAll(false, [A, B]);
    expect(PUT).toHaveBeenCalledTimes(1);
    PUT.mockResolvedValueOnce({ error: { error: { code: "reading_same" } } }).mockResolvedValueOnce({ data: { verdict: "right", better: null } });
    await one.sendAll(false, [A, B]);
    seen = one.useAnswers();
    expect([Object.keys(seen.kept), Object.keys(seen.arrived), seen.failed[A]]).toEqual([[A], [B], "reading_same"]);
  });

  it("of staff stays off the computer, which others use too", async () => {
    const one = await fresh();
    one.beginAnswers(true);
    PUT.mockResolvedValueOnce(broken);
    await one.sendAnswer(true, A, { verdict: "right", better: null });
    expect(phone.size).toBe(0);
    expect(one.leftBehind(one.useAnswers(), [])).toEqual([A]);
    expect(PUT.mock.calls[0]![0]).toBe("/api/v1/admin/amharic/texts/{text_hash}");
  });

  it(`is over when ${BRAND} no longer has the text`, async () => {
    const one = await fresh();
    one.beginAnswers(false);
    PUT.mockResolvedValueOnce({ error: { error: { code: "reading_text_changed" } } });
    await one.sendAnswer(false, A, { verdict: "right", better: null });
    seen = one.useAnswers();
    expect([seen.kept, seen.failed[A], phone.size]).toEqual([{}, "reading_text_changed", 0]);
  });
});

it("reads from the phone nothing that is no answer", async () => {
  const { keptOn } = await fresh();
  for (const raw of [null, "", "x", "[]", "null", '{"a":1}', JSON.stringify({ [A]: null }), JSON.stringify({ [A]: { verdict: "better", better: 3 } }), JSON.stringify({ __proto__x: { verdict: "right", better: null } })]) expect(keptOn(raw)).toEqual({});
  expect(keptOn(JSON.stringify({ [A]: { verdict: "right", better: null } }))).toEqual({ [A]: { verdict: "right", better: null } });
});

it("a failure never moves the page while somebody writes at another text", () => {
  expect(readFileSync(new URL("../components/reading/TextToRead.tsx", import.meta.url), "utf8")).not.toMatch(/ProblemNotice|scrollIntoView/);
});
