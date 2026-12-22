// When a panel over the page closes by itself, without a browser (D-124).
import { afterEach, expect, it, vi } from "vitest";

vi.mock("react", async (original) => ({ ...(await original<typeof import("react")>()), useEffect: (run: () => void) => run() }));

import { PanelManners } from "./PanelManners";

afterEach(() => vi.unstubAllGlobals());

it("a panel closes when the turned screen has room for it beside the page, not when a screen has less room than before", () => {
  let open = true;
  const panel = Object.assign(new EventTarget(), {
    matches: () => open,
    hidePopover: () => {
      open = false;
    },
  });
  const wide = new EventTarget();
  vi.stubGlobal("document", { getElementById: () => panel });
  vi.stubGlobal("window", { matchMedia: () => wide });
  PanelManners({ id: "filters" });
  const turn = (matches: boolean) => wide.dispatchEvent(Object.assign(new Event("change"), { matches }));
  // The browser says this a moment after the change. The panel that the
  // keyboard opened in between closed again at once.
  turn(false);
  expect(open).toBe(true);
  turn(true);
  expect(open).toBe(false);
});
