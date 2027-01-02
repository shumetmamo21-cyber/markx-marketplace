"use client";

import { useEffect, useState } from "react";

import { browserApi } from "@/lib/api/browser";
import { fill, type Locale } from "@/lib/i18n";
import { howMany, type Unit, unitWord, type UnitWords } from "@/lib/units";

import { QuantityField } from "./QuantityField";
import { type Room, RoomNotice } from "./RoomNotice";

/** What the product's page knows of how many may be ordered (D-215). `most`: what the shop gives in one
 * order; `room`: what MarkX takes of this person, read with the page for one. */
export type Count = { lang: Locale; unit: Unit; units: UnitWords; most: number | null; room: Room | null; t: { quantity: string; fewer: string; more: string; most: string } };

/** How many, and what stands in the way of so many, before anything is typed. `santim`: what one costs. */
export function HowMany({ count, offerId, santim, value, onPick }: { count: Count; offerId: string | null; santim: number; value: number; onPick: (quantity: number) => void }) {
  const { lang, unit, units, most, t } = count;
  const first = count.room;
  // What was asked for so many; the page's own answer is the one for one of it.
  const [asked, setAsked] = useState<{ of: string; room: Room } | null>(null);
  const [round, setRound] = useState(0);
  const beyond = first !== null && offerId !== null && (round > 0 || value > Math.min(first.pieces_of_product ?? Infinity, first.pieces_of_shop ?? Infinity) || value * santim >= first.at_most_santim);
  const of = `${offerId}:${value}:${round}`;
  useEffect(() => {
    if (!beyond) return;
    let here = true;
    const timer = setTimeout(() => void browserApi.GET("/api/v1/checkout/room", { params: { query: { offer_id: offerId, quantity: value, lang } } }).then(({ data }) => {
      if (here && data) setAsked({ of, room: data });
    }), 250);
    return () => {
      here = false;
      clearTimeout(timer);
    };
  }, [beyond, of, offerId, value, lang]);
  return (
    <div className="space-y-2">
      <QuantityField value={value} onPick={onPick} unit={unitWord(value, unit, units)} t={t} />
      {most === null ? null : <p role="status" className={`text-sm ${value > most ? "font-semibold text-clay" : "text-slate"}`}>{fill(t.most, { count: howMany(most, unit, units) })}</p>}
      {/* Until the next answer is there the last one stays: else the notice, with its button, would go and come. */}
      <RoomNotice room={beyond && asked?.of.startsWith(`${offerId}:`) ? asked.room : first} onConfirmed={() => setRound((n) => n + 1)} />
    </div>
  );
}
