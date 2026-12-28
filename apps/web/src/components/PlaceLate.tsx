"use client";

import { type ComponentProps, useRef, useState } from "react";

import { NETWORK_FAILED } from "@/lib/api/browser";
import { BUTTON_QUIET } from "@/lib/ui";

import type { PlaceNow } from "./PlaceNow";
import { ProblemNotice } from "./Resilience";
import { useLater } from "./useLater";

/** Whoever goes on while the phone still looks is led back here: the address would go without the
 * point, and nobody would say so. */
export const backToThePlace = (page: ParentNode) => page.querySelector<HTMLElement>("[data-place=asking]")?.focus();

/** "Use the place where I am now" (D-164): its button. What follows on a press is loaded with the
 * press, because few press it and the pages that ask for an address are nearly full. From the press on
 * the page waits, as while the phone looks. */
export function PlaceLate(props: Omit<ComponentProps<typeof PlaceNow>, "pressed">) {
  const { later, failed, bring } = useLater(false);
  const [pressed, setPressed] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  if (later) return <later.PlaceNow {...props} pressed={pressed} />;
  const { words, off, onAsking } = props;
  const asks = (now: boolean) => {
    setPressed(now);
    onAsking(now);
    box.current?.focus();
  };
  const press = () => {
    asks(true);
    void bring().then((came) => came || asks(false));
  };
  return (
    <div ref={box} tabIndex={-1} role="group" aria-label={words.now} className="space-y-2" data-place={pressed ? "asking" : "none"}>
      <p role="status" className="text-sm empty:hidden">{pressed ? words.asking : null}</p>
      {/* A form that holds only this is not an empty one (`isTyped`). */}
      {pressed ? <input type="hidden" name="place" value="here" /> : null}
      {pressed ? (
        <button type="button" onClick={() => asks(false)} className={BUTTON_QUIET}>{words.without}</button>
      ) : (
        <>
          <button type="button" disabled={off} onClick={press} className={BUTTON_QUIET}>{words.now}</button>
          <p className="text-sm text-slate">{words.hint}</p>
          {failed ? <ProblemNotice code={NETWORK_FAILED} retry={press} /> : null}
        </>
      )}
    </div>
  );
}
