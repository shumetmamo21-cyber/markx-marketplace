"use client";

import { useEffect, useRef, useState } from "react";

import { apiErrorText, type ErrorTexts, fill, type Messages } from "@/lib/i18n";
import type { PaperLink } from "@/lib/papers";
import { BUTTON, BUTTON_QUIET } from "@/lib/ui";

import { ProblemNotice } from "./Resilience";

export type PhotoWords = ErrorTexts & { applying: Pick<Messages["applying"], "hide" | "larger" | "smaller" | "photoOf"> };

/** A paper of a shop, opened on the page itself with one press (D-156): a phone may block a
 * new tab. The picture comes through a link that MarkX makes for this person at that moment,
 * works for five minutes, and is written down with every look (blueprint D.3). `link` asks
 * for it, and answers with its address or with the code of a refusal. */
export function PaperPhoto({ name, open, loud = false, link, t }: { name: string; open: string; loud?: boolean; link: () => PaperLink; t: PhotoWords }) {
  const [url, setUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [large, setLarge] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const frame = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const closed = useRef(false);
  const p = t.applying;
  useEffect(() => {
    if (url) frame.current?.focus();
    // Back to the button that opened it, which stands there again.
    else if (closed.current) opener.current?.focus();
  }, [url]);
  const show = async () => {
    setBusy(true);
    setProblem(null);
    const answer = await link();
    setBusy(false);
    if ("url" in answer) setUrl(answer.url);
    else setProblem(answer.code);
  };
  const label = fill(p.photoOf, { paper: name });
  return (
    <div className="space-y-2">
      {url ? (
        <>
          <div ref={frame} tabIndex={0} role="group" aria-label={label} className="max-h-[80dvh] overflow-auto rounded-card border border-line bg-mist">
            {/* eslint-disable-next-line @next/next/no-img-element -- behind a link of five minutes, for this person alone */}
            <img
              src={url}
              alt={label}
              className={large ? "w-[250%] max-w-none" : "max-h-[78dvh] w-full object-contain"}
              onError={() => {
                setUrl(null);
                setProblem("network_unavailable");
              }}
            />
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" aria-pressed={large} onClick={() => setLarge(!large)} className={`${BUTTON_QUIET} text-sm`}>{large ? p.smaller : p.larger}</button>
            <button type="button" onClick={() => { closed.current = true; setUrl(null); setLarge(false); }} className={`${BUTTON_QUIET} text-sm`}>{p.hide}<span className="sr-only"> ({name})</span></button>
          </div>
        </>
      ) : (
        <button ref={opener} type="button" aria-disabled={busy || undefined} onClick={() => { if (!busy) void show(); }} className={`${loud ? BUTTON : BUTTON_QUIET} text-sm`}>{open}<span className="sr-only"> ({name})</span></button>
      )}
      {problem ? <ProblemNotice code={problem} text={apiErrorText(t, problem)} retry={() => void show()} busy={busy} className="text-sm font-semibold text-clay" /> : null}
    </div>
  );
}
