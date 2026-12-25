"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { sessionMark } from "@/lib/api/browser";
import { dropTyped, keepTyped, putBack, typedBefore, valuesOf } from "@/lib/typed-kept";

/** Keeps what is typed in these fields on the phone until `sent` is called (D-156,
 * `lib/typed-kept.ts`), and puts it back when the page comes again: `back` is true then.
 * `where`: whose form, and which. */
export function useTyped(where: string, fields: readonly string[]) {
  const form = useRef<HTMLFormElement>(null);
  const [back, setBack] = useState(false);
  const session = useRef<string | undefined>(undefined);
  useEffect(() => {
    session.current = sessionMark();
    const before = typedBefore(where);
    if (before && form.current && putBack(form.current, before, fields)) setBack(true);
  }, [where, fields]);
  const onInput = useCallback((event: FormEvent<HTMLFormElement>) => {
    // Not once somebody has signed out, or another person in, in another tab.
    if (session.current && sessionMark() === session.current) keepTyped(where, valuesOf(event.currentTarget, fields));
  }, [where, fields]);
  const sent = useCallback(() => {
    dropTyped(where);
    setBack(false);
  }, [where]);
  return { form, onInput, back, sent };
}
