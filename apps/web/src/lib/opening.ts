// What the screen does between a tap and the page it asks for (D-123).

/** The shapes that `components/OpeningScreen.tsx` draws: a product; a page of
 * product cards under a heading or a shop's name; product cards with their
 * filters; and lines one below the other, like the cart. */
export type Shape = "product" | "list" | "results" | "rows";

const SHAPES: Record<string, Shape> = { "": "list", s: "list", c: "results", search: "results", p: "product" };

/** The shape of the page an address of this site leads to. */
export function shapeOf(address: string): Shape {
  const [, , page = "", , under] = new URL(address, "https://markx.invalid").pathname.split("/");
  // Under a product or a shop: the page that shares it; or the search in the shop's goods (D-193).
  if (page === "s" && under === "search") return "results";
  return under ? "rows" : (SHAPES[page] ?? "rows");
}

/** The address a form asks for: what was said in it, in order, without what
 * was left empty. */
export function askedFor(path: string, said: Iterable<[string, FormDataEntryValue]>): string {
  const query = new URLSearchParams();
  for (const [name, value] of said) {
    if (typeof value === "string" && value.trim()) query.append(name, value.trim());
  }
  const words = query.toString();
  return words ? `${path}?${words}` : path;
}

const STEP = "markxOpening";

/** Gives a tap a step of its own in the browser's history, which the page it
 * asks for then takes (every such move is a "replace"). While that page is on
 * its way, the phone's Back therefore takes back the tap; without this step
 * it left the page one was still on, for the one before it. */
export function stepOfItsOwn(address: string): void {
  const state: unknown = window.history.state;
  if (typeof state === "object" && state !== null && STEP in state) return;
  if (new URL(address, window.location.href).href === window.location.href) return;
  // Next.js copies its own state into the entry, as for the side menu's (D-118).
  window.history.pushState({ [STEP]: true }, "");
}
