import { readdirSync, readFileSync } from "node:fs";

import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
/** What the API says when asked who is there. */
let answer: { data?: object; response: { status: number } } = { response: { status: 401 } };
let asked: string[] = [];
vi.mock("./api/server", () => ({
  serverApi: async () => ({
    GET: async (path: string) => {
      asked.push(path);
      return answer;
    },
  }),
}));
/** The cookies that the visitor's browser sent. */
let jar = new Set(["markx_session"]);
vi.mock("next/headers", () => ({ cookies: async () => jar }));

import { getCartCount, getMe, getSignedIn } from "./session";

// D-124: only the API's own "nobody" sends someone away to sign in. While it
// could not answer, a signed-in person was sent there too, to sign in for
// nothing.

describe("who is signed in", () => {
  it("is nobody only where the API says so; whatever else goes wrong is a fault with its own page", async () => {
    answer = { response: { status: 401 } };
    expect(await getSignedIn()).toBeNull();
    expect(await getMe()).toBeNull();
    for (const status of [429, 500, 502, 503]) {
      answer = { response: { status } };
      await expect(getSignedIn(), String(status)).rejects.toThrow(`the API answered ${status}`);
      // A page that is for everybody goes on without knowing.
      expect(await getMe(), String(status)).toBeNull();
    }
    answer = { data: { id: "me" }, response: { status: 200 } };
    expect(await getSignedIn()).toEqual({ id: "me" });
    expect(await getMe()).toEqual({ id: "me" });
  });

  it("is nobody, without a question to the API, where the browser sent no cookie of a session (D-170)", async () => {
    answer = { data: { id: "me", items: 3 }, response: { status: 200 } };
    asked = [];
    jar = new Set(["markx_language"]);
    expect([await getSignedIn(), await getMe(), await getCartCount()]).toEqual([null, null, 0]);
    expect(asked).toEqual([]);
    // Somebody without an account has a cart all the same.
    jar = new Set(["markx_cart"]);
    expect([await getMe(), await getCartCount()]).toEqual([null, 3]);
    jar = new Set(["markx_session"]);
    expect(await getCartCount()).toBe(3);
    expect(asked).toEqual(["/api/v1/cart/count", "/api/v1/cart/count"]);
  });

  it("is asked in this way by every page and frame that sends a visitor to sign in", () => {
    const files = (folder: URL): URL[] => readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
      const at = new URL(encodeURIComponent(entry.name) + (entry.isDirectory() ? "/" : ""), folder);
      return entry.isDirectory() ? files(at) : /^(page|layout)\.tsx$/.test(entry.name) ? [at] : [];
    });
    const sending = files(new URL("../app/%5Blang%5D/", import.meta.url))
      .map((file) => [decodeURIComponent(file.pathname), readFileSync(file, "utf8")] as const)
      .filter(([, source]) => /redirect\((`[^`]*\/sign-in|accountSignIn\()/.test(source));
    expect(sending.length).toBeGreaterThanOrEqual(8);
    for (const [path, source] of sending) {
      expect(source, path).toContain("await getSignedIn()");
      expect(source, path).not.toMatch(/\bgetMe\b/);
    }
  });
});
