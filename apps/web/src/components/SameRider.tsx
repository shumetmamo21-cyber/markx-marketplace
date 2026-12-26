"use client";

import { fill } from "@/lib/i18n";
import { BUTTON_QUIET } from "@/lib/ui";

import { riderWho } from "./RiderThen";

/** A parcel that goes out once more (D-164): one press writes the name and the number of the rider
 * before into the form it stands in, and leads to its button. Nothing is sent by it. */
export function SameRider({ before, words }: { before: { rider_name?: string | null; rider_phone?: string | null }; words: string }) {
  const who = riderWho(before);
  if (!who) return null;
  return (
    <button
      type="button"
      className={BUTTON_QUIET}
      onClick={(event) => {
        const { form } = event.currentTarget;
        const write = (name: string, value: string | null | undefined) => {
          const field = form?.elements.namedItem(name);
          if (field instanceof HTMLInputElement) field.value = value ?? "";
        };
        write("name", before.rider_name);
        write("phone", before.rider_phone);
        form?.querySelector<HTMLButtonElement>("[type=submit]")?.focus();
      }}
    >
      <span className="min-w-0 wrap-anywhere">{fill(words, { who })}</span>
    </button>
  );
}
