"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { browserApi, errorCode, sendForm, UPLOAD_TIMEOUT_MS } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, type Locale, type Messages } from "@/lib/i18n";
import { CHECK } from "@/lib/icons";
import { ownPaper } from "@/lib/papers";
import { stillMissing } from "@/lib/shops";
import { PAPER, shrinkPhoto } from "@/lib/shrink-photo";
import { END_FIELDS } from "@/lib/typed-kept";
import { BUTTON, BUTTON_QUIET, CARD, FIELD } from "@/lib/ui";
import type { BoxesWords } from "@/lib/shop-form-words";

import { Icon } from "../Icon";
import { PaperPhoto } from "../PaperPhoto";
import { ProblemNotice } from "../Resilience";
import type { Proof } from "./MoneyProof";
import { PayoutForm, SubmitApplicationForm } from "./ApplicationForms";
import { useTyped } from "./useTyped";

// Everything an application still needs, on one page (D-156): a box for each paper, one for
// the account into which the shop is paid, and below them the button that sends it all. A
// photo is sent as soon as it is chosen, so nothing of it waits for a second press, and what
// has been sent is MarkX's to keep: the page may be closed at any moment.

type Schemas = components["schemas"];
export type Paper = Schemas["DocumentOut"];
export type PaperType = "owner_id" | "business_licence" | "tin_certificate" | "shop_photo" | "other";
type T = Pick<Messages, "applying" | "apiErrors" | "moneyProof"> & { seller: BoxesWords; labels: Pick<Messages["labels"], "docType" | "payoutKind"> };

/** The papers that say until when they hold; nobody is asked for the day of the others. */
const ENDS: ReadonlySet<string> = new Set<PaperType>(["owner_id", "business_licence"]);
/** At least so much of a photo arrives in a second, also on a slow network. */
const BYTES_A_SECOND = 20_000;
/** Refusals that are over in a moment: the same photo is offered to go again. */
const LATER: ReadonlySet<string> = new Set(["pictures_busy", "rate_limited", "storage_unavailable"]);
/** One photo is made smaller at a time: two would need a small phone's whole memory. */
let turn: Promise<unknown> = Promise.resolve();
const inTurn = (file: File) => {
  const mine = turn.then(() => shrinkPhoto(file, PAPER));
  turn = mine;
  return mine;
};

export function ApplicationBoxes({ lang, sellerId, papers, missing, account, proof, signIn, owes, t }: {
  lang: Locale;
  sellerId: string;
  /** Each paper MarkX asks this shop for, with the photo it has of it. Where staff asked for
   * another one, `other` stands among them: each photo sent there stays beside the last. */
  papers: { type: PaperType; sent: Paper | null }[];
  /** The API's own list of what is missing. */
  missing: readonly string[];
  account: Schemas["PayoutAccountOut"] | null;
  proof: Proof;
  signIn: string;
  /** A bill comes first (D-131): it cannot be sent until that is paid. */
  owes: boolean;
  t: T;
}) {
  /** What was sent since the page came, which its list does not know yet. */
  const [since, setSince] = useState<readonly string[]>([]);
  /** Photos on their way: the application waits for them, or they would come after it. */
  const [going, setGoing] = useState(0);
  const arrived = (code: string) => setSince((before) => [...before, code]);
  const left = missing.filter((code) => !since.includes(code));
  return (
    <>
      <ul className="grid gap-3 lg:grid-cols-2">
        {papers.map(({ type, sent }) => (
          <li key={type} className="min-w-0">
            <PaperBox sellerId={sellerId} type={type} known={sent} onSent={() => arrived(`document:${type}`)} onGoing={(on) => setGoing((count) => count + (on ? 1 : -1))} t={t} />
          </li>
        ))}
        <li className="min-w-0">
          <AccountBox sellerId={sellerId} known={account} proof={proof} signIn={signIn} onSent={() => arrived("payout_account")} t={t} />
        </li>
      </ul>
      {owes ? null : <SubmitApplicationForm sellerId={sellerId} missing={stillMissing(t, lang, left)} waits={going > 0 ? t.applying.sendsFirst : undefined} t={t} />}
    </>
  );
}

function Box({ title, good, done, children }: { title: string; good: string; done: boolean; children: ReactNode }) {
  return (
    <section className={`${CARD} h-full space-y-3 p-4`} data-box={done ? "sent" : "missing"}>
      <div>
        <h3 className="font-extrabold">{title}</h3>
        <p className="text-sm text-slate">{good}</p>
      </div>
      {children}
    </section>
  );
}

function Sent({ words }: { words: string }) {
  return <p role="status" className="flex items-center gap-2 font-semibold text-highland"><Icon d={CHECK} className="h-5 w-5" />{words}</p>;
}

type Shown = { url: string; file: File };

function PaperBox({ sellerId, type, known, onSent, onGoing, t }: { sellerId: string; type: PaperType; known: Paper | null; onSent: () => void; onGoing: (on: boolean) => void; t: T }) {
  const router = useRouter();
  const a = t.applying;
  const name = type === "other" ? a.otherTitle : t.labels.docType[type];
  const [mine, setMine] = useState<Paper | null>(null);
  const [shown, setShown] = useState<Shown | null>(null);
  const [state, setState] = useState<"rest" | "shrinking" | "sending">("rest");
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const urls = useRef<string[]>([]);
  // The pictures are let go with the page.
  useEffect(() => () => urls.current.forEach((url) => URL.revokeObjectURL(url)), []);
  const look = (file: File) => {
    const url = URL.createObjectURL(file);
    urls.current.push(url);
    setShown({ url, file });
  };

  const send = async (file: File) => {
    setState("sending");
    setProblem(null);
    const form = new FormData();
    form.set("doc_type", type);
    form.set("file", file, file.name);
    const { ok, body } = await sendForm(`/api/v1/seller/${sellerId}/documents`, form, UPLOAD_TIMEOUT_MS + (file.size / BYTES_A_SECOND) * 1000);
    setState("rest");
    if (!ok) return setProblem({ code: errorCode(body), text: apiErrorText(t, errorCode(body)) });
    setMine(body as Paper);
    onSent();
    router.refresh();
  };
  const choose = async (file: File) => {
    setProblem(null);
    setState("shrinking");
    onGoing(true); // also while it waits for its turn to be made smaller
    // Shown at once where it is small enough; a camera's own size only once it is smaller.
    const small = await inTurn(file);
    look(small);
    await send(small);
    onGoing(false);
  };
  const again = async (file: File) => {
    onGoing(true);
    await send(file);
    onGoing(false);
  };

  // What the page knows is newer when staff have looked at it meanwhile.
  const paper = mine && known?.id !== mine.id ? mine : known;
  const busy = state !== "rest";
  const right = paper?.review_status === "accepted";
  const wrong = paper?.review_status === "rejected";
  const there = paper !== null && !wrong;
  return (
    <Box title={name} good={a[`good_${type}`]} done={there && !busy && !problem}>
      {shown ? (
        // eslint-disable-next-line @next/next/no-img-element -- the photo on this phone
        <img
          key={shown.url}
          src={shown.url}
          alt={fill(a.photoOf, { paper: name })}
          className="max-h-72 w-full rounded-card bg-mist object-contain"
          // A phone that cannot draw its own photo: it is sent all the same.
          onError={(event) => { event.currentTarget.hidden = true; }}
        />
      ) : null}
      {busy ? <p role="status" className="font-semibold">{state === "shrinking" ? a.shrinking : a.sending}</p>
        : problem ? <ProblemNotice code={problem.code} text={problem.text} always={LATER.has(problem.code)} retry={shown ? () => void again(shown.file) : undefined} />
          : right ? <Sent words={a.right} />
            : wrong ? <p className="font-semibold text-clay wrap-anywhere">{fill(a.wrong, { note: paper.review_note ?? "" })}</p>
              : there ? <Sent words={a.sent} /> : null}
      {there && !shown && !busy ? <PaperPhoto key={paper.id} name={name} open={a.show} link={() => ownPaper(sellerId, paper.id)} t={t} /> : null}
      {there && !right && ENDS.has(type) ? <EndField key={paper.id} sellerId={sellerId} type={type} paper={paper} onWritten={setMine} onGoing={onGoing} t={t} /> : null}
      {right && type !== "other" ? null : (
        <label className={`${there ? BUTTON_QUIET : BUTTON} w-full cursor-pointer has-focus-visible:outline-3`} style={busy ? { opacity: 0.6 } : undefined}>
          {there || shown ? a.again : a.choose}<span className="sr-only"> ({name})</span>
          <input
            type="file"
            name={type}
            // Not switched off while a photo goes: the keyboard would lose its place.
            aria-disabled={busy || undefined}
            onClick={(event) => { if (busy) event.preventDefault(); }}
            // The phone itself asks whether to take one or to choose one that is there.
            accept="image/jpeg,image/png,image/webp"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = ""; // the same one may be chosen again
              if (file && !busy) void choose(file);
            }}
            className="sr-only"
          />
        </label>
      )}
    </Box>
  );
}

/** The day on which a paper ends, written down as soon as it is chosen. */
function EndField({ sellerId, type, paper, onWritten, onGoing, t }: { sellerId: string; type: PaperType; paper: Paper; onWritten: (paper: Paper) => void; onGoing: (on: boolean) => void; t: T }) {
  const { form, onInput, sent } = useTyped(`${sellerId}:${type}`, END_FIELDS);
  const [problem, setProblem] = useState<{ code: string; text: string } | null>(null);
  const [done, setDone] = useState(false);
  const saved = useRef(paper.expires_on ?? "");
  const running = useRef(false);
  const field = () => form.current?.elements.namedItem("expires_on") as HTMLInputElement | null;
  const write = async () => {
    // One after another: what is chosen meanwhile goes after it, whatever the answer was.
    if (running.current) return;
    running.current = true;
    for (let at = field(); at?.validity.valid && at.value !== saved.current; ) {
      const value = at.value;
      setProblem(null);
      const { data, error } = await browserApi.PUT("/api/v1/seller/{seller_id}/documents/{document_id}/end", { params: { path: { seller_id: sellerId, document_id: paper.id } }, body: { expires_on: value || null } });
      const now = field();
      if (data) {
        saved.current = value;
        onWritten(data);
        if (now?.value === value) {
          setDone(true);
          sent();
        }
      } else if (now?.value === value) {
        setProblem({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
        break;
      }
      at = now;
    }
    running.current = false;
    going(false);
  };
  // The application waits for a day that is on its way, as for a photo.
  const waited = useRef(false);
  const tell = useRef(onGoing);
  const going = (on: boolean) => {
    if (waited.current === on) return;
    waited.current = on;
    tell.current(on);
  };
  useEffect(() => {
    const [counts, last] = [waited, tell];
    return () => { if (counts.current) last.current(false); };
  }, []);
  // A phone's wheel of days, or a year that is being typed, says many days on the way.
  const soon = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const writeSoon = () => {
    setDone(false);
    going(true);
    clearTimeout(soon.current);
    soon.current = setTimeout(() => void latest.current(), 700);
  };
  const latest = useRef(write);
  useEffect(() => {
    latest.current = write;
  });
  // A day that was chosen before the page went, and never arrived.
  useEffect(() => void latest.current(), []);
  return (
    <form ref={form} onInput={onInput} onSubmit={(event) => { event.preventDefault(); void write(); }} className="space-y-1">
      <label className="block space-y-1">
        <span className="block text-sm font-semibold">{t.applying.ends}</span>
        <input type="date" name="expires_on" defaultValue={paper.expires_on ?? ""} onChange={writeSoon} onBlur={() => void write()} className={FIELD} />
      </label>
      {problem ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" /> : done ? <p role="status" className="text-sm font-semibold text-highland">{t.applying.endKept}</p> : null}
    </form>
  );
}

function AccountBox({ sellerId, known, proof, signIn, onSent, t }: { sellerId: string; known: Schemas["PayoutAccountOut"] | null; proof: Proof; signIn: string; onSent: () => void; t: T }) {
  const a = t.applying;
  const [changing, setChanging] = useState(false);
  return (
    <Box title={t.seller.payoutTitle} good={a.good_payout} done={known !== null}>
      {known ? (
        <>
          <Sent words={a.sent} />
          <p className="text-sm wrap-anywhere">
            <span className="block font-semibold">{known.provider_name} · {t.labels.payoutKind[known.kind as keyof typeof t.labels.payoutKind] ?? known.kind}</span>
            {known.account_name} · {fill(t.seller.payoutEnding, { last4: known.account_last4 })}
          </p>
        </>
      ) : null}
      {known && !changing ? <button type="button" onClick={() => setChanging(true)} className={`${BUTTON_QUIET} w-full`}>{a.change}</button> : (
        <>
          <PayoutForm
            sellerId={sellerId}
            proof={known ? proof : "none"}
            signIn={signIn}
            t={t}
            kinds={t.labels.payoutKind}
            onSaved={() => {
              setChanging(false);
              onSent();
            }}
          />
          <p className="text-sm text-slate">{a.numberNotKept}</p>
        </>
      )}
    </Box>
  );
}
