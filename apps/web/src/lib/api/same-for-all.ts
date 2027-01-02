// What is the same for everybody is asked once, and not once more for each visitor (D-170): the
// categories of the menu, the published rules in the foot, the places MarkX brings to, and the
// products of the home page. Each page asks for three of these, so on a busy evening most of the work
// was to say the same again.
//
// An answer is kept for `seconds` (PROVISIONAL P-170-4), and whoever asks while it is on its way
// waits for that one. Nothing of a person is ever kept: only these paths, asked without cookies.
// A product's own page, the cart and the checkout always ask afresh (D-055).

const SAME_FOR_ALL = new Set([
  "/api/v1/catalog/categories",
  "/api/v1/rules",
  "/api/v1/delivery/zones",
  "/api/v1/search/home",
  // Whether Telegram is switched on, which every page asks for its words (D-200).
  "/api/v1/auth/methods",
]);
const AT_MOST = 100; // so many different questions, in the two languages, are kept

type Kept = { until: number; answer: Promise<{ status: number; type: string; body: string }> };

export function rememberingFetch(ask: (request: Request) => Promise<Response>, seconds: number, now: () => number = Date.now) {
  const kept = new Map<string, Kept>();

  return async (request: Request): Promise<Response> => {
    const { pathname, search } = new URL(request.url);
    // Whoever has hidden a shop sees other products than everybody (D-216).
    if (seconds <= 0 || request.method !== "GET" || !SAME_FOR_ALL.has(pathname) || request.headers.has("x-markx-own")) return ask(request);
    // Inside Telegram and in the app nothing digital is shown (D-204).
    const question = `${pathname}${search} ${request.headers.has("x-markx-shell")}`;
    let one = kept.get(question);
    let own = false;
    if (!one || one.until <= now()) {
      own = true;
      const headers = new Headers(request.headers);
      headers.delete("cookie");
      const answer = ask(new Request(request, { headers })).then(async (response) => ({
        status: response.status,
        type: response.headers.get("content-type") ?? "application/json",
        body: await response.text(),
      }));
      one = { until: now() + seconds * 1000, answer };
      if (kept.size >= AT_MOST) kept.clear();
      kept.set(question, one);
      // A failure is nobody else's: the next one asks again.
      const mine = one;
      const forget = () => {
        if (kept.get(question) === mine) kept.delete(question);
      };
      answer.then((got) => got.status !== 200 && forget(), forget);
    }
    const { status, type, body } = await one.answer;
    // "Too many from this place" was said to somebody else.
    if (status === 429 && !own) return ask(request);
    return new Response(body, { status, headers: { "content-type": type } });
  };
}
