"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";

import type { AccountFormTexts } from "@/lib/account-words";
import { useActing } from "@/lib/acting";
import { browserApi, errorCode, forgetDrafts } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { forgetKey } from "@/lib/guest-order";
import { apiErrorText, fill, type Messages } from "@/lib/i18n";
import { tellNextPage } from "@/lib/next-page";
import { AREA, BUTTON, BUTTON_DANGER, BUTTON_FINAL, BUTTON_QUIET, CHOICE, FIELD } from "@/lib/ui";

import { DoneLine } from "./DoneLine";
import { FoldTitle } from "./Fold";
import { useSay } from "./Notices";
import { PhotoUpload } from "./PhotoUpload";
import { ProblemNotice } from "./Resilience";

// The buyer's account (blueprint I.5, C-08, H.5): each form sends the
// person's choice and shows the API's answer in words.

type T = AccountFormTexts;

/** `leaves`: what it does takes the form off the page, so the words stand above
 * the list it is in (`Notices`). */
function AccountForm({ t, onSubmit, children, label, done, button = BUTTON, leaves = false }: { t: T; onSubmit: (form: FormData) => Promise<{ error?: unknown }>; children?: ReactNode; label: string; done?: string; button?: string; leaves?: boolean }) {
  const { busy, act } = useActing();
  const say = useSay();
  const [message, setMessage] = useState<{ ok: boolean; text: string; code: string } | null>(null);
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        const element = event.currentTarget;
        void act(async () => {
          setMessage(null);
          say?.("");
          const { error } = await onSubmit(new FormData(element));
          if (error) {
            setMessage({ ok: false, text: apiErrorText(t, errorCode(error)), code: errorCode(error) });
            return false;
          }
          const words = done ?? t.account.saved;
          if (leaves && say) say(words);
          else setMessage({ ok: true, text: words, code: "" });
          element.reset();
          return true;
        });
      }}
    >
      {children}
      <button type="submit" disabled={busy} className={button}>{label}</button>
      {message?.ok ? <DoneLine words={message.text} /> : null}
      {message && !message.ok ? <ProblemNotice code={message.code} text={message.text} retry="submit" busy={busy} /> : null}
    </form>
  );
}

/** The person's name, which shops see on their orders. */
export function NameForm({ name, t }: { name: string | null; t: T }) {
  return (
    <AccountForm t={t} label={t.account.save} onSubmit={(form) => browserApi.PATCH("/api/v1/me", { body: { name: String(form.get("name") ?? "").trim() } })}>
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{t.account.name}</span>
        <input name="name" maxLength={80} autoComplete="name" defaultValue={name ?? ""} className={FIELD} />
      </label>
    </AccountForm>
  );
}

/** The language MarkX writes to the person in: its notifications, and its
 * messages by Telegram, SMS and email. The pages have their own choice. */
export function MessageLanguageForm({ language, t }: { language: string; t: T }) {
  const a = t.account;
  return (
    <AccountForm t={t} label={a.save} onSubmit={(form) => browserApi.PATCH("/api/v1/me", { body: { language: String(form.get("language")) } })}>
      <fieldset>
        <legend className="mb-2 text-sm font-semibold">{a.language}</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {(["am", "en"] as const).map((code) => (
            <label key={code} className={CHOICE}>
              <input type="radio" name="language" value={code} defaultChecked={language === code} className="h-5 w-5" />
              {code === "am" ? a.languageAm : a.languageEn}
            </label>
          ))}
        </div>
      </fieldset>
    </AccountForm>
  );
}

export function RemoveAddress({ addressId, t }: { addressId: string; t: T }) {
  return (
    <AccountForm t={t} leaves button={BUTTON_DANGER} label={t.account.addressRemove} done={t.account.addressRemoved} onSubmit={() => browserApi.DELETE("/api/v1/me/addresses/{address_id}", { params: { path: { address_id: addressId } } })} />
  );
}

/** An address with a point on the map (D-164) says so, and it can be taken away again. */
export function TakePlaceAway({ addressId, t }: { addressId: string; t: T }) {
  return (
    <AccountForm t={t} leaves button={BUTTON_DANGER} label={t.account.placeAway} done={t.account.placeGone} onSubmit={() => browserApi.DELETE("/api/v1/me/addresses/{address_id}/map-point", { params: { path: { address_id: addressId } } })}>
      <p className="text-sm">{t.account.placeThere}</p>
    </AccountForm>
  );
}

// The gate photo on one saved address (C-08; D-107), folded away unless `open`
// says otherwise: its title says that there is one, and it is fetched when it
// is looked at. The API keeps it privately without its location data; only the
// buyer and the shop delivering an order there see it. The photo is made
// smaller first (S-06).
export function GatePhoto({ addressId, url, landmark, open, t }: { addressId: string; url: string | null; landmark: string; open: boolean; t: T }) {
  const a = t.account;
  // From then on the reader folds it.
  const [first] = useState(open);
  // Each photo taken away: "saved" is not said of it any more.
  const [removed, setRemoved] = useState(0);
  return (
    <details open={first} className="space-y-2 border-t border-line">
      <FoldTitle className="text-sm">{url ? a.gateThere : a.gateTitle}</FoldTitle>
      <p className="text-sm text-slate">{a.gateLead}</p>
      {url ? (
        // eslint-disable-next-line @next/next/no-img-element -- a private five-minute link from the API (D-107)
        <img src={url} alt={fill(a.gateAlt, { landmark })} loading="lazy" className="h-48 w-full rounded-card border border-line bg-white object-contain" />
      ) : null}
      <PhotoUpload key={removed} path={`/api/v1/me/addresses/${encodeURIComponent(addressId)}/gate-photo`} label={a.gateChoose} send={a.gateUpload} sent={a.gateSaved} t={t} />
      {url ? (
        <AccountForm
          t={t}
          button={BUTTON_DANGER}
          label={a.gateRemove}
          done={a.gateRemoved}
          onSubmit={async () => {
            const answer = await browserApi.DELETE("/api/v1/me/addresses/{address_id}/gate-photo", { params: { path: { address_id: addressId } } });
            if (!answer.error) setRemoved((count) => count + 1);
            return answer;
          }}
        />
      ) : removed ? <DoneLine words={a.gateRemoved} /> : null}
    </details>
  );
}

export function MarkNotificationsRead({ t }: { t: T }) {
  return <AccountForm t={t} leaves button={BUTTON_QUIET} label={t.account.markRead} done={t.account.allRead} onSubmit={() => browserApi.POST("/api/v1/me/notifications/read", {})} />;
}

export function DataRequestForm({ t, kinds }: { t: T; kinds: Messages["labels"]["dataRequestKind"] }) {
  const a = t.account;
  return (
    <AccountForm
      t={t}
      label={a.requestSend}
      done={a.requestSent}
      onSubmit={(form) => {
        const note = String(form.get("note") ?? "").trim();
        return browserApi.POST("/api/v1/me/data-requests", {
          body: { kind: String(form.get("kind")) as components["schemas"]["DataRequestIn"]["kind"], note: note || null },
        });
      }}
    >
      <fieldset className="space-y-2">
        <legend className="mb-2 text-sm font-semibold">{a.requestKind}</legend>
        {(["export", "correct", "delete"] as const).map((kind) => (
          <label key={kind} className={CHOICE}>
            <input type="radio" name="kind" value={kind} defaultChecked={kind === "export"} className="h-5 w-5" />
            {kinds[kind]}
          </label>
        ))}
      </fieldset>
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{a.requestNote}</span>
        <textarea name="note" maxLength={5000} rows={2} className={AREA} />
      </label>
    </AccountForm>
  );
}

/** `home`: where it leads, which says that it is done (`JustDone`). */
export function SignOutEverywhere({ home, t }: { home: string; t: T }) {
  const router = useRouter();
  const { busy, act } = useActing();
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const signOut = () => act(async () => {
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/auth/sign-out-everywhere", {});
    if (error) {
      setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
      return false;
    }
    forgetKey();
    forgetDrafts();
    tellNextPage("signed-out-everywhere");
    router.push(home);
    return true;
  });
  return (
    <div className="space-y-1">
      <button
        type="button"
        disabled={busy}
        onClick={() => void signOut()}
        className={BUTTON_DANGER}
      >
        {t.account.signOutEverywhere}
      </button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={() => void signOut()} busy={busy} /> : null}
    </div>
  );
}

/** "Cancel this code": the owner stops a recovery code MarkX staff made for
 * their account, during its waiting period (D-119, review D2). */
export function CancelRecovery({ t }: { t: T }) {
  const { busy, act } = useActing();
  const say = useSay();
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const cancel = () => act(async () => {
    setProblem(null);
    const { error } = await browserApi.POST("/api/v1/me/recovery/cancel", {});
    if (error) setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
    else say?.(t.account.recoveryCancelled);
    return !error;
  });
  return (
    <div className="space-y-1">
      <button type="button" disabled={busy} onClick={() => void cancel()} className={BUTTON_FINAL}>
        {t.account.recoveryCancel}
      </button>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry={() => void cancel()} busy={busy} /> : null}
    </div>
  );
}
