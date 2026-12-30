"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { browserApi, errorCode, forgetDrafts, hasSignedOut } from "@/lib/api/browser";
import { forgetKey } from "@/lib/guest-order";
import { LEAVE } from "@/lib/icons";
import { BUTTON_QUIET } from "@/lib/ui";

import { Icon } from "./Icon";
import { ProblemNotice } from "./Resilience";

// Signing out must reach the server, which ends the session: when the
// connection fails, the person is told so and stays where they are, rather
// than being sent to the home page still signed in (D-100). So is anyone whose
// session the API did not end for another reason (D-133); one that had ended
// already leads home as before. The button waits
// until that page has come: a second tap would only sign out nobody (D-124).
/** `onOut`: once they are out, before the next page. */
export function SignOutButton({ label, home, onOut, className = `${BUTTON_QUIET} w-full sm:w-auto` }: { label: string; home: string; onOut?: () => void; className?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [leaving, start] = useTransition();
  const [failed, setFailed] = useState("");
  const signOut = async () => {
    setBusy(true);
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/auth/sign-out", {});
    setBusy(false);
    if (!hasSignedOut(error)) return setFailed(errorCode(error));
    forgetKey();
    forgetDrafts();
    onOut?.();
    start(() => {
      router.replace(home);
      router.refresh();
    });
  };
  return (
    <div className="space-y-1">
      <button type="button" disabled={busy || leaving} onClick={signOut} className={className}>
        <Icon d={LEAVE} />
        {label}
      </button>
      {failed ? <ProblemNotice code={failed} always retry={() => void signOut()} busy={busy} className="text-sm font-semibold text-clay" /> : null}
    </div>
  );
}
