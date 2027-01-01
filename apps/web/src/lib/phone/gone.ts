// What a page runs when its network goes (D-203), and when MarkX has a new version. It is fetched from
// the phone's own worker (`/gone.js`) in that moment, so no page carries it. Sent as text: nothing from
// outside the function may be used.

export type GoneWords = { am: { gone: string; back: string }; en: { gone: string; back: string } };

export function gone(w: Window & { markxGone?: { why: string; again?: (why: string) => void } }, d: Document, words: GoneWords, colours: { ink: string; mint: string; line: string }): void {
  let away = false;
  let bar: HTMLElement | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  // How often something was sent again without a press, one after the other, and when last.
  let tries = 0;
  let pressedAt = 0;
  const first = d.documentElement.lang === "en" ? (["en", "am"] as const) : (["am", "en"] as const);

  function say(what: "gone" | "back") {
    if (!bar) {
      bar = d.createElement("div");
      bar.setAttribute("role", "status");
      bar.setAttribute("data-no-network", "");
      bar.style.cssText = `position:fixed;left:0;right:0;top:0;z-index:60;padding:12px 16px;background:${colours.mint};color:${colours.ink};border-bottom:1px solid ${colours.line};font-weight:600;text-align:center`;
      d.body.append(bar);
    }
    bar.replaceChildren(
      ...first.map((lang) => {
        const line = d.createElement("p");
        line.lang = lang;
        line.style.margin = "0";
        line.textContent = words[lang][what];
        return line;
      }),
    );
  }

  async function look() {
    clearTimeout(timer);
    young();
    try {
      const answer = await fetch("/healthz", { cache: "no-store" });
      if (!answer.ok) throw new Error();
    } catch {
      clearTimeout(timer);
      timer = setTimeout(look, 4_000);
      return;
    }
    if (!away) return;
    away = false;
    say("back");
    setTimeout(() => {
      if (away) return;
      bar?.remove();
      bar = null;
    }, 4_000);
    again();
  }

  // What did not arrive is sent once more, by the page's own button for it: only what may go twice and
  // counts once, such as an order with its own key (`itself` in `Resilience.tsx`), only while nothing
  // was changed since, only for ten minutes, and three times at most, each after a longer while. Then
  // the button is one like every other, and stays so through whatever comes: nobody gets an order that
  // they gave up hours ago. A price, a payment or a half-written sentence waits for a press anyway.
  const stood = new WeakMap<Element, number>();
  const themselves = () => [...d.querySelectorAll<HTMLButtonElement>('button[data-retry="itself"]')];
  const waits = (one: Element) => one.setAttribute("data-retry", "");
  function young() {
    const now = Date.now();
    return themselves().filter((one) => {
      if (!stood.has(one)) stood.set(one, now);
      if (tries < 3 && now - stood.get(one)! < 600_000) return true;
      waits(one);
      return false;
    });
  }
  function again() {
    for (const one of young()) {
      if (one.disabled || !one.offsetParent) continue;
      tries++;
      pressedAt = Date.now();
      one.click();
    }
  }
  // Something else broke off: what was pressed last is long through (a call is given up after half a
  // minute), so this is counted anew.
  function anotherOne() {
    young();
    setTimeout(young, 50); // the page draws its button in this moment: from now on it grows old
    if (!away && Date.now() - pressedAt > 40_000) tries = 0;
  }
  function changed(event: Event) {
    if (event.isTrusted) themselves().forEach(waits);
  }

  function lost() {
    anotherOne();
    away = true;
    say("gone");
    clearTimeout(timer);
    timer = setTimeout(look, 4_000);
  }
  // One call broke off. That alone is no lost network, and nothing is said of one: it is looked for first.
  function broke() {
    if (away) return;
    anotherOne();
    clearTimeout(timer);
    fetch("/healthz", { cache: "no-store" }).then(
      (answer) => (answer.ok ? void (timer = setTimeout(again, 2_000 * 4 ** tries)) : lost()),
      lost,
    );
  }

  // Another page cannot come now, and what is typed on this one would be lost: it stays. An order whose
  // code is kept here opens all the same.
  function pressed(event: Event) {
    // Somebody tries by hand: from here it is counted anew.
    if (event.isTrusted && (event.target as Element | null)?.closest?.("[data-retry]")) tries = pressedAt = 0;
    if (!away) return;
    const link = (event.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
    if (!link || link.origin !== location.origin || link.hasAttribute("download")) return;
    if (link.pathname + link.search === location.pathname + location.search) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    // The network may be back since it was last looked for.
    void look().then(async () => {
      if (!away) return link.click();
      say("gone");
      if (await w.caches?.match(link.pathname + link.search)) location.assign(link.href);
    });
  }
  function sent(event: Event) {
    if (!away || !(event.target as HTMLFormElement).hasAttribute("action")) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const form = event.target as HTMLFormElement;
    void look().then(() => (away ? say("gone") : form.requestSubmit()));
  }

  // A new version is there. The page is read anew the next time somebody comes back to it, unless they
  // have typed something or a panel is open. A page that is asked for comes from the new one anyway.
  function anew() {
    if (d.visibilityState !== "visible" || away) return;
    // What stands in a field may have been typed: a page cannot tell it from what stood there before.
    const typed = [...d.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input:not([type=hidden]),textarea")].some((field) => (field.type === "checkbox" || field.type === "radio" ? (field as HTMLInputElement).checked !== (field as HTMLInputElement).defaultChecked : !field.readOnly && field.value !== "")) || [...d.querySelectorAll("option")].some((one) => one.selected !== one.defaultSelected && one.parentElement?.querySelector("[selected]"));
    if (!typed && !d.querySelector("dialog[open]")) location.reload();
  }

  function why(what: string) {
    if (what === "new") d.addEventListener("visibilitychange", anew);
    else broke();
  }
  d.addEventListener("click", pressed, true);
  d.addEventListener("submit", sent, true);
  d.addEventListener("input", changed, true);
  d.addEventListener("change", changed, true);
  w.addEventListener("offline", lost);
  w.addEventListener("markx-lost", broke);
  w.addEventListener("online", () => away && void look());
  const asked = w.markxGone;
  if (asked) {
    asked.again = why;
    why(asked.why);
  }
}
