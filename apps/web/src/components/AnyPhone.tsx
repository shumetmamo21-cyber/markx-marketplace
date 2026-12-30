"use client";

import { useState } from "react";

import { useActing } from "@/lib/acting";
import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText, type ErrorTexts, type Messages } from "@/lib/i18n";
import { BUTTON_QUIET, HEADING, LINK } from "@/lib/ui";

import { Note } from "./Note";
import { PageLink } from "./PageLink";
import { ProblemNotice } from "./Resilience";

/** Somebody who signs in with Telegram alone cannot show the code once the phone is lost: an email address
 * with a password opens the order on any phone (D-183). It can be put away for good. */
export function AnyPhone({ href, t }: { /** Where an address is added. */ href: string; t: ErrorTexts & { orders: Pick<Messages["orders"], "anyPhoneTitle" | "anyPhone" | "anyPhoneGo" | "anyPhoneNo"> } }) {
  const o = t.orders;
  const { busy, act } = useActing();
  const [failed, setFailed] = useState("");
  const close = () => act(async () => {
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/me/orders/any-phone/close", {});
    if (error) setFailed(errorCode(error));
    return !error;
  });
  return (
    <Note as="section" aria-labelledby="any-phone" className="space-y-2" data-any-phone="">
      <h2 id="any-phone" className={HEADING}>{o.anyPhoneTitle}</h2>
      <p className="text-sm">{o.anyPhone}</p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <PageLink href={href} className={LINK}>{o.anyPhoneGo}</PageLink>
        <button type="button" disabled={busy} onClick={() => void close()} className={BUTTON_QUIET}>{o.anyPhoneNo}</button>
      </div>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => void close()} busy={busy} /> : null}
    </Note>
  );
}
