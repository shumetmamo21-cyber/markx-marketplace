"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, type Messages } from "@/lib/i18n";
import { CHECK, NEXT } from "@/lib/icons";
import { BUTTON_QUIET, HEADING } from "@/lib/ui";

import { Icon } from "../Icon";
import { Note } from "../Note";
import { PageLink } from "../PageLink";
import { ProblemNotice } from "../Resilience";

type Step = components["schemas"]["FirstStepOut"];

/** What a shop that was just approved does first (D-147): each step leads to the page that
 * is there for it, and is ticked by what is done there. The box goes when all are done, or
 * when the shop closes it. */
export function FirstSteps({ sellerId, steps, links, t }: { sellerId: string; steps: Step[]; links: Record<Step["key"], string>; t: Pick<Messages, "firstSteps" | "apiErrors"> }) {
  const f = t.firstSteps;
  const { busy, act } = useActing();
  const [failed, setFailed] = useState("");
  const close = () => act(async () => {
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/seller/{seller_id}/first-steps", { params: { path: { seller_id: sellerId } }, body: { what: "closed" } });
    if (error) setFailed(errorCode(error));
    return !error;
  });
  if (!steps.length) return null;
  return (
    <Note tone="ask" as="section" aria-labelledby="first-steps" className="space-y-2">
      <h2 id="first-steps" className={HEADING}>{f.title}</h2>
      <p className="text-sm">{fill(f.done, { done: steps.filter((step) => step.done).length, all: steps.length })}</p>
      <ol className="space-y-1">
        {steps.map((step, index) => (
          <li key={step.key}>
            <PageLink href={links[step.key]} className="group flex min-h-12 items-center gap-3 rounded-card py-1">
              <span aria-hidden="true" className={`grid h-7 w-7 shrink-0 place-items-center rounded-full border text-sm font-bold ${step.done ? "border-highland bg-highland text-white" : "border-highland bg-white text-pine"}`}>{step.done ? <Icon d={CHECK} className="h-4 w-4" /> : index + 1}</span>
              <span className="min-w-0 flex-1">
                <span className={`block group-hover:underline ${step.done ? "text-slate" : "font-semibold"}`}>{f[step.key]}<span className="sr-only"> {step.done ? f.isDone : f.isOpen}</span></span>
                {step.done ? null : <span className="block text-sm text-slate">{f[`${step.key}Lead`]}</span>}
              </span>
              {step.done ? null : <Icon d={NEXT} className="h-4 w-4 text-slate" />}
            </PageLink>
          </li>
        ))}
      </ol>
      <button type="button" disabled={busy} onClick={() => void close()} className={BUTTON_QUIET}>{f.close}</button>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void close()} busy={busy} /> : null}
    </Note>
  );
}
