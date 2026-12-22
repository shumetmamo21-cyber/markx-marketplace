"use client";

import { useId, useState } from "react";

import { useActing } from "@/lib/acting";
import { errorCode, sendForm } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts } from "@/lib/i18n";
import { withShrunkPhoto } from "@/lib/shrink-photo";
import { BUTTON, BUTTON_QUIET, FILE } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { useSay } from "./Notices";
import { ProblemNotice } from "./Resilience";

type Props = {
  /** The API route that takes the photo as the multipart field `file`. */
  path: string;
  label: string;
  send: string;
  sent: string;
  t: ErrorTexts;
};

// One photo upload (a shop's real photo or logo, evidence on a problem, a
// buyer's gate photo). The photo is made smaller on the phone first, to save
// data (S-06, D-107); the API still cleans the file, removes its location and
// camera data, and enforces every limit (D-062). This only sends what the
// person picked and says the answer.
export function PhotoUpload({ path, label, send, sent, t }: Props) {
  const { busy, act } = useActing();
  const id = useId();
  const [chosen, setChosen] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  const say = useSay();
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        const form = event.currentTarget;
        void act(async () => {
          setMessage(null);
          // What was said last of the photos above is over now.
          say?.("");
          const { ok, body } = await sendForm(path, await withShrunkPhoto(new FormData(form)));
          setMessage(ok ? { ok, text: sent, code: "" } : { ok, text: apiErrorText(t, errorCode(body)), code: errorCode(body) });
          if (ok) {
            form.reset();
            setChosen(false);
          }
          return ok;
        });
      }}
    >
      <label htmlFor={`${id}-file`} className="block text-sm font-semibold">{label}</label>
      <input id={`${id}-file`} name="file" type="file" accept="image/jpeg,image/png,image/webp" required onChange={(event) => setChosen(event.target.value !== "")} className={FILE} />
      {/* The loud button of the page only once there is a photo to send. */}
      <button type="submit" disabled={busy} className={chosen ? BUTTON : BUTTON_QUIET}>{send}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}
