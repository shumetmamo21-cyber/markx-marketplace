"use client";

import { useSyncExternalStore } from "react";

// The answer countdown on a new order (blueprint I.5). The server renders the
// deadline as a time; within its last hour the browser shows the minutes left
// instead, updated twice a minute. The time to answer runs in opening hours
// only, so an order of the evening is due the next morning, and nobody counts
// 839 minutes.
const TICK = 30_000;
const LAST_MINUTES = 60;
function subscribe(callback: () => void) {
  const id = setInterval(callback, TICK);
  return () => clearInterval(id);
}
const tick = () => Math.floor(Date.now() / TICK);
const serverTick = () => null;

export function Countdown({ deadline, byText, leftText, lateText }: { deadline: string; byText: string; leftText: string; lateText: string }) {
  const now = useSyncExternalStore(subscribe, tick, serverTick);
  const minutes = now === null ? null : Math.ceil((new Date(deadline).getTime() - now * TICK) / 60_000);
  if (minutes === null || minutes > LAST_MINUTES) return <span>{byText}</span>;
  if (minutes <= 0) return <span className="font-semibold text-clay">{lateText}</span>;
  return <span className="font-semibold">{leftText.replace("{minutes}", String(minutes))}</span>;
}
