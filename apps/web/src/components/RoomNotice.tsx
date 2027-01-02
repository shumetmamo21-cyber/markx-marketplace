"use client";

import { useEffect, useRef, useState } from "react";

import type { components } from "@/lib/api/schema";

import { ConfirmNumber } from "./ConfirmNumber";
import { Note } from "./Note";

export type Room = components["schemas"]["RoomOut"];

/** More than somebody may order whose number nobody has confirmed (D-215): said before anything is typed,
 * with the one button that confirms it in Telegram, and how to order all the same without. Once it is
 * confirmed, `onConfirmed` reads anew what holds now, and which number has to stand in the order is said. */
export function RoomNotice({ room, onConfirmed, id }: { room: Room | null; onConfirmed: () => void; /** Both checkouts lead here with `#` and this. */ id?: string }) {
  // The number was confirmed right here: then it is said which one, also when nothing else is to say.
  const [here, setHere] = useState(false);
  const asks = Boolean(room?.words.length && room.confirm);
  const said = useRef<HTMLParagraphElement>(null);
  const done = here && !asks;
  // It comes a moment after the page: whoever was led here is brought to it then.
  const place = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (asks && id && window.location.hash === `#${id}`) place.current?.scrollIntoView();
  }, [asks, id]);
  useEffect(() => {
    // The button went with the question: whoever goes by keyboard or by ear stands on what came of it.
    if (done) said.current?.focus({ preventScroll: true });
  }, [done]);
  if (!room || (!room.words.length && !(here && room.confirmed))) return null;
  return (
    <div ref={place} data-room="" id={id} className="scroll-mt-16">
      <Note tone={room.words.length ? "ask" : "good"} className="space-y-2 text-sm">
        {/* It comes while somebody changes the number: whoever goes by ear hears it, once it stands still. */}
        <div role="status" className="space-y-2 empty:hidden">{room.words.map((words, at) => <p key={words} className={at ? "" : "font-semibold"}>{words}</p>)}</div>
        {asks ? <ConfirmNumber confirm={{ ...room.confirm!, confirmed: "" }} onConfirmed={() => { setHere(true); onConfirmed(); }} />
          : room.confirmed ? <p ref={said} tabIndex={-1} role="status" className="font-semibold text-highland">{room.confirmed}</p> : null}
      </Note>
    </div>
  );
}
