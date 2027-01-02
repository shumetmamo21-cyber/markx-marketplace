import { describe, expect, it } from "vitest";

import { whichShell } from "./shell";

// Which tab is the app (D-204), run as a page runs it. `made`: for whom the server made the page.
function page({ app, cookie, made, keeps = true }: { app: boolean; cookie: string; made: "" | "1" | undefined; keeps?: boolean }) {
  const store = new Map<string, string>(app ? [["markx_app", "1"]] : []);
  const state = { cookie, reloads: 0 };
  const w = {
    sessionStorage: { getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => void store.set(key, value) },
    location: { reload: () => { state.reloads += 1; } },
  };
  const load = (now: "" | "1" | undefined) => {
    const ready: (() => void)[] = [];
    const d = {
      hidden: false,
      get cookie() { return state.cookie; },
      set cookie(value: string) { if (keeps) state.cookie = value.includes("=app") ? "markx_shell=app" : ""; },
      addEventListener: (name: string, run: () => void) => { if (name === "DOMContentLoaded") ready.push(run); },
      getElementById: () => ({ dataset: { app: now } }),
    };
    new Function("window", "document", whichShell(false))(w, d);
    for (const run of ready) run();
  };
  load(made);
  return { state, load, kept: () => store.get("markx_app") };
}

describe("the app beside the browser", () => {
  it("leaves a page alone that was made for the tab that shows it", () => {
    expect(page({ app: true, cookie: "markx_shell=app", made: "1" }).state.reloads).toBe(0);
    expect(page({ app: false, cookie: "", made: "" }).state.reloads).toBe(0);
    // A page that shows no goods says nothing of it.
    expect(page({ app: true, cookie: "markx_shell=app", made: undefined }).state.reloads).toBe(0);
  });
  it("asks again for a page that was made for the other one, though the word is there by now", () => {
    const app = page({ app: true, cookie: "markx_shell=app", made: "" });
    expect(app.state.reloads).toBe(1);
    app.load("1");
    expect([app.state.reloads, app.kept()]).toEqual([1, "1"]);
    expect(page({ app: false, cookie: "", made: "1" }).state.reloads).toBe(1);
  });
  it("never goes round and round", () => {
    const app = page({ app: true, cookie: "markx_shell=app", made: "" });
    for (let n = 0; n < 3; n += 1) app.load("");
    expect(app.state.reloads).toBe(3);
    // A browser that keeps no cookie is asked once by nobody.
    expect(page({ app: true, cookie: "", made: "", keeps: false }).state.reloads).toBe(0);
  });
});
