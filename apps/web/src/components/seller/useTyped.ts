"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { sessionMark } from "@/lib/api/browser";
import type { MyPlace } from "@/lib/my-place";
import { dropTyped, keepTyped, putBack, typedBefore, valuesOf } from "@/lib/typed-kept";

/** Keeps what is typed in these fields on the phone until `sent` is called (D-156,
 * `lib/typed-kept.ts`), and puts it back when the page comes again: `back` is true then.
 * `where`: whose form, and which. */
export function useTyped(where: string, fields: readonly string[], onBack?: (values: Readonly<Record<string, string>>) => void) {
  const form = useRef<HTMLFormElement>(null);
  const [back, setBack] = useState(false);
  const session = useRef<string | undefined>(undefined);
  useEffect(() => {
    session.current = sessionMark();
    const before = typedBefore(where);
    if (before && form.current && putBack(form.current, before, fields)) {
      setBack(true);
      onBack?.(before);
    }
  }, [where, fields, onBack]);
  const keep = useCallback((from: HTMLFormElement | null) => {
    // Not once somebody has signed out, or another person in, in another tab.
    if (from && session.current && sessionMark() === session.current) keepTyped(where, valuesOf(from, fields));
  }, [where, fields]);
  const onInput = useCallback((event: FormEvent<HTMLFormElement>) => keep(event.currentTarget), [keep]);
  const sent = useCallback(() => {
    dropTyped(where);
    setBack(false);
  }, [where]);
  return { form, onInput, back, sent, keep };
}

/** The same for a form that asks for a town (D-180): it is taken from a list and not typed, and the
 * phone keeps it with the rest, in a hidden field `town`, whose value is `field`. */
export function useTypedWithTown(where: string, fields: readonly string[], start: MyPlace | null) {
  const [town, setTown] = useState(start);
  const typed = useTyped(where, fields, useCallback((values: Readonly<Record<string, string>>) => {
    const before = townOf(values.town);
    if (before) setTown(before);
  }, []));
  const { form, keep } = typed;
  const field = JSON.stringify(town ?? "");
  const first = useRef(field);
  useEffect(() => {
    // Once it stands in the form; and not what stood there at the beginning.
    if (field !== first.current) keep(form.current);
    first.current = field;
  }, [field, form, keep]);
  return { typed, town, setTown, field };
}

function townOf(kept: string | undefined): MyPlace | null {
  try {
    const one = JSON.parse(kept ?? "null") as MyPlace | null;
    return one && typeof one.zone === "string" && typeof one.en === "string" && typeof one.am === "string" ? one : null;
  } catch {
    return null;
  }
}
