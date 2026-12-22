"use client";

import { useEffect } from "react";

/** Three moments in which a panel that slides up (`.sheet`) has to close and
 * cannot know it without a script (D-123): when the screen is turned and has
 * room to show it beside the page, when the keyboard goes on to the page it
 * covers, and when what was chosen in it has been asked for. */
export function PanelManners({ id }: { id: string }) {
  useEffect(() => {
    const panel = document.getElementById(id);
    if (!panel || !("hidePopover" in panel)) return;
    const close = () => {
      if (panel.matches(":popover-open")) panel.hidePopover();
    };
    const wide = window.matchMedia("(width >= 64rem)");
    // Not when it has less room: that is said a moment late, and would close
    // what was opened in the meantime.
    const turned = (event: MediaQueryListEvent) => {
      if (event.matches) close();
    };
    const left = (event: FocusEvent) => {
      if (event.relatedTarget instanceof Node && !panel.contains(event.relatedTarget)) close();
    };
    const asked = (event: Event) => {
      if (event.type === "submit" || (event.target instanceof Element && event.target.closest("a"))) close();
    };
    wide.addEventListener("change", turned);
    panel.addEventListener("focusout", left);
    panel.addEventListener("submit", asked);
    panel.addEventListener("click", asked);
    return () => {
      wide.removeEventListener("change", turned);
      panel.removeEventListener("focusout", left);
      panel.removeEventListener("submit", asked);
      panel.removeEventListener("click", asked);
    };
  }, [id]);
  return null;
}
