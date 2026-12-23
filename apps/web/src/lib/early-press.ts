// On a slow phone a page is there seconds before its scripts, and until they have
// come a button does nothing: what was pressed was lost, and a form lost what was
// typed (D-136). `EARLY_PRESS` stands at the top of every page, small and without
// anything to load. It keeps the last button pressed, or the form sent, and marks
// it; `pressEarly` does it once the page answers. Links, menus that open by
// themselves and forms that lead to an address (search, filters) need no script and
// go on as they are. One press, one action: pressed twice it is done once.

type Early = { button: HTMLButtonElement | null; stop: () => void };
declare global {
  interface Window {
    markxEarly?: Early;
  }
}

/** Runs in the page before anything else: plain, and as old as any phone's browser. */
function keep(w: Window, d: Document) {
  const early: Early = {
    button: null,
    stop() {
      d.removeEventListener("click", pressed, true);
      d.removeEventListener("submit", sent, true);
    },
  };
  function mark(button: HTMLButtonElement | null) {
    if (early.button) early.button.removeAttribute("data-early");
    early.button = button;
    if (button) button.setAttribute("data-early", "");
  }
  function pressed(event: Event) {
    const at = event.target as Element | null;
    const button = at && at.closest ? at.closest("button") : null;
    // Not one that opens a panel by itself: a second press would close it again. One
    // that sends a form: when the browser has looked at what was typed.
    if (button && !button.hasAttribute("popovertarget") && !(button.type === "submit" && button.form)) mark(button);
  }
  function sent(event: Event) {
    const form = event.target as HTMLFormElement;
    if (form.hasAttribute("action") || form.method === "dialog") return;
    event.preventDefault();
    mark(((event as SubmitEvent).submitter as HTMLButtonElement | null) || form.querySelector<HTMLButtonElement>("button[type=submit],button:not([type])"));
  }
  d.addEventListener("click", pressed, true);
  d.addEventListener("submit", sent, true);
  w.markxEarly = early;
}

export const EARLY_PRESS = `(${keep.toString()})(window,document)`;

/** The page answers now: what was pressed before is done, if it is still there. */
export function pressEarly(w: Window) {
  const early = w.markxEarly;
  if (!early) return;
  delete w.markxEarly;
  early.stop();
  const { button } = early;
  if (!button) return;
  button.removeAttribute("data-early");
  if (button.isConnected && !button.disabled) button.click();
}
