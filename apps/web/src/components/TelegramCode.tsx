"use client";

import { useRef, useState } from "react";

import { fill, type Messages } from "@/lib/i18n";
import { codeDigits } from "@/lib/telegram-code";
import { BUTTON, FIELD } from "@/lib/ui";

/** The field for the code MarkX's bot shows (F-25, D-130), on the sign-in pages
 * and on the account page. It takes a pasted code and shows the number keys.
 * `onCode` answers whether the code was the right one, or null when it could
 * not be asked: what was typed then stays. */
export function TelegramCode({ t, lead, submit, triesLeft, busy, onCode }: { t: Messages["telegramCode"]; lead: string; submit: string; triesLeft: number | null; busy: boolean; onCode: (code: string) => Promise<boolean | null> }) {
  const [code, setCode] = useState("");
  const [wrong, setWrong] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  return (
    <form
      method="post"
      className="space-y-3"
      onSubmit={async (event) => {
        event.preventDefault();
        setWrong(false);
        const right = await onCode(code);
        if (right !== false) return;
        setCode("");
        setWrong(true);
        field.current?.focus();
      }}
    >
      <p className="font-semibold">{lead}</p>
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{t.label}</span>
        <input
          ref={field}
          name="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          required
          pattern="[0-9]{6}"
          title={t.sixDigits}
          value={code}
          onChange={(event) => setCode(codeDigits(event.target.value))}
          aria-invalid={wrong || undefined}
          aria-describedby={wrong ? "telegram-code-wrong telegram-code-never" : "telegram-code-never"}
          className={`${FIELD} text-center text-2xl tracking-[0.3em]`}
        />
      </label>
      {wrong ? <p id="telegram-code-wrong" role="alert" className="font-semibold text-clay">{triesLeft === null ? t.wrong : fill(triesLeft === 1 ? t.wrongOneLeft : t.wrongLeft, { left: triesLeft })}</p> : null}
      <button type="submit" disabled={busy} className={`${BUTTON} w-full`}>{busy ? t.checking : submit}</button>
      <p id="telegram-code-never" className="text-sm text-slate">{t.never}</p>
    </form>
  );
}
