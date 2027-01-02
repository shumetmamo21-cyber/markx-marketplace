"use client";

import { type FormEvent, useEffect, useEffectEvent, useRef, useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { forgetLink } from "@/lib/email-link";
import { formatPrice } from "@/lib/format";
import { apiErrorText, fill, type Locale } from "@/lib/i18n";
import { times } from "@/lib/units";
import { mapHref, placeOf } from "@/lib/place";
import { payWords, RIDER_REASONS, type RiderWords } from "@/lib/rider-words";
import { sendOnce } from "@/lib/send-once";

import { useEmailLink } from "../EmailLinks";
import { ProblemNotice } from "../Resilience";

// One delivery, for its rider (S-15, D-161): a small phone, bright sun, a slow network, and
// no account. The link's token stays in this tab and goes to the API in the body of a call. The
// page comes at once and asks for the delivery itself; when a call is lost, the same press is
// sent again and nothing is done or counted twice.

type View = components["schemas"]["RiderViewOut"];
type Delivery = components["schemas"]["RiderDeliveryOut"];
type Reason = (typeof RIDER_REASONS)[number];
type Problem = { code: string; text: string };

// Dark on white, large, and with borders that stand out: it is read in the sun.
const BOX = "space-y-3 rounded-card border-2 border-slate bg-white p-4";
const BIG = "flex min-h-14 w-full items-center justify-center gap-2 rounded-card border-2 px-3 py-2 text-center text-xl font-bold wrap-anywhere disabled:opacity-60";
const GREEN = `${BIG} border-transparent bg-highland text-white`;
const WHITE = `${BIG} border-highland bg-white text-pine`;
const TITLE = "text-xl font-extrabold";
/** After so long a page that comes back into sight is read again. */
const OLD_MS = 30_000;

const Call = ({ phone, words, look }: { phone: string; words: string; look: string }) => <a href={`tel:${phone}`} className={look}><span>{words}<span className="block text-lg" dir="ltr">{phone}</span></span></a>;

export function RiderPage({ lang, t, contact = null, payment }: { lang: Locale; t: RiderWords; /** How to reach MarkX, where it is published. */ contact?: string | null; payment: Record<string, string> }) {
  const r = t.rider;
  const token = useEmailLink("rider");
  const [view, setView] = useState<{ of: string; is: View } | null>(null);
  const [problem, setProblem] = useState<(Problem & { of: string }) | null>(null);
  const [asks, setAsks] = useState(0);
  const read = useRef(0);
  // Another link may have been opened in this tab while an answer was on its way: what is said
  // of the one before is nothing for this page any more.
  const current = useRef(token);
  useEffect(() => { current.current = token; }, [token]);
  const show = (of: string, is: View) => {
    if (of !== current.current) return;
    read.current = Date.now();
    setProblem(null);
    setView({ of, is });
  };
  const refused = (of: string, error: unknown) => {
    if (of !== current.current) return;
    const code = errorCode(error);
    if (code === "rider_link_ended") {
      // Nothing about the buyer stays on the page, nor the link in the tab.
      setView(null);
      forgetLink(window, "rider");
    }
    setProblem({ of, code, text: apiErrorText(t, code) });
  };
  const answered = useEffectEvent((of: string, data: View | undefined, error: unknown) => {
    if (data) show(of, data);
    // What stands there stays when only the network is gone, but not longer than the link works.
    else if (view?.of !== of || errorCode(error) === "rider_link_ended") refused(of, error);
    else if (Date.parse(view.is.expires_at) <= Date.now()) refused(of, { error: { code: "rider_link_ended" } });
  });
  useEffect(() => {
    if (!token) return;
    let wanted = true;
    void browserApi.POST("/api/v1/rider/look", { params: { query: { lang } }, body: { token } }).then(({ data, error }) => {
      if (wanted) answered(token, data, error);
    });
    return () => {
      wanted = false;
    };
  }, [token, lang, asks]);
  const expires = view?.is.expires_at;
  useEffect(() => {
    if (!expires) return;
    const over = setTimeout(() => setAsks((n) => n + 1), Math.max(0, Date.parse(expires) - Date.now()) + 1_000);
    return () => clearTimeout(over);
  }, [expires]);
  // The shop may have ended the link, or another phone the delivery, while this one was away.
  useEffect(() => {
    const back = () => {
      if (document.visibilityState === "visible" && Date.now() - read.current > OLD_MS) setAsks((n) => n + 1);
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);

  if (token === undefined) return <p className="text-lg">{t.waits}</p>;
  if (problem && (!token || problem.of === token)) {
    return <div className={BOX}><ProblemNotice code={problem.code} text={problem.text} className="text-xl font-bold text-clay" retry={() => { setProblem(null); setAsks((n) => n + 1); }} always={problem.code === "rate_limited"} /></div>;
  }
  if (token === null) return <p className="text-lg font-semibold" data-no-link="">{r.noLink}</p>;
  if (view?.of !== token) return <p className="text-lg" role="status">{t.waits}</p>;
  const { is } = view;
  const { shop, delivery } = is;
  const place = placeOf(delivery?.place);
  if (!delivery) return <Ended state={is.state} shop={shop} t={t} />;
  return (
    <div className="space-y-4" data-rider="open">
      <section className={BOX} aria-labelledby="take">
        <h2 id="take" className={TITLE}>{r.take}</h2>
        <ul className="space-y-1 text-lg">
          {delivery.items.map((item, index) => (
            <li key={index} className="wrap-anywhere"><strong>{times(item.quantity, item.unit, t.units)}</strong> {item.title}{item.variant_label ? ` · ${item.variant_label}` : ""}</li>
          ))}
        </ul>
        <p className="text-lg wrap-anywhere">{fill(r.from, { shop: shop.name })}</p>
        <Call phone={shop.phone} words={r.callShop} look={WHITE} />
      </section>
      <section className={BOX} aria-labelledby="bring">
        <h2 id="bring" className={TITLE}>{r.bring}</h2>
        <dl className="space-y-2 text-lg">
          {([[r.area, [delivery.area, delivery.zone].filter((one, at, all) => one && all.indexOf(one) === at).join(" · ")], [r.landmark, delivery.landmark], [r.notes, delivery.notes], [r.buyer, delivery.buyer.name]] as const).map(([name, words]) => words ? (
            <div key={name}><dt className="text-base font-semibold">{name}</dt><dd className="whitespace-pre-line text-xl font-bold wrap-anywhere">{words}</dd></div>
          ) : null)}
        </dl>
        {place ? <a href={mapHref(place, navigator.userAgent, r.mapName)} className={WHITE} data-map="">{r.openMap}</a> : null}
        {delivery.buyer.phone ? <Call phone={delivery.buyer.phone} words={r.callBuyer} look={GREEN} /> : null}
        {delivery.buyer.phone2 ? <Call phone={delivery.buyer.phone2} words={r.callSecond} look={WHITE} /> : null}
        {delivery.has_gate_photo ? <Gate token={token} t={t} /> : null}
      </section>
      <section className={BOX} aria-labelledby="pay">
        <h2 id="pay" className={TITLE}>{r.pay}</h2>
        {delivery.paid ? <p className="text-xl font-bold">{r.paid}</p> : (
          <>
            <p className="text-3xl font-extrabold wrap-anywhere" data-to-pay="">{formatPrice(delivery.to_pay_santim, lang)}</p>
            <p className="text-lg wrap-anywhere">{payWords(r, shop.name, formatPrice(delivery.to_pay_santim, lang), delivery.payment_method, payment[delivery.payment_method ?? ""] ?? delivery.payment_method ?? "", delivery.payment_reference)}</p>
          </>
        )}
      </section>
      <AtTheDoor token={token} lang={lang} t={t} contact={contact} delivery={delivery} done={(next) => show(token, next)} ended={(error) => refused(token, error)} />
    </div>
  );
}

/** What came of it. Nothing about the buyer stands here any more. */
function Ended({ state, shop, t }: { state: View["state"]; shop: View["shop"]; t: RiderWords }) {
  const r = t.rider;
  const line = useRef<HTMLHeadingElement>(null);
  useEffect(() => line.current?.focus(), []);
  const [title, words] = { handed_over: [r.doneTitle, r.doneLead], not_delivered: [r.failedTitle, r.failedLead], over: [r.overTitle, r.overLead], open: [r.overTitle, r.overLead] }[state];
  return (
    <section className={BOX} data-rider={state} role="status">
      <h2 ref={line} tabIndex={-1} className="text-2xl font-extrabold">{title}</h2>
      <p className="text-lg">{words}</p>
      <p className="text-lg wrap-anywhere">{fill(r.from, { shop: shop.name })}</p>
      <Call phone={shop.phone} words={r.callShop} look={WHITE} />
    </section>
  );
}

/** The photo of the gate, after the words have come: they are what the errand needs first. */
function Gate({ token, t }: { token: string; t: RiderWords }) {
  const r = t.rider;
  const [photo, setPhoto] = useState<{ url: string } | Problem | null>(null);
  const [asks, setAsks] = useState(0);
  useEffect(() => {
    let url = "";
    let wanted = true;
    void browserApi.POST("/api/v1/rider/gate-photo", { body: { token }, parseAs: "blob" }).then(({ data, error }) => {
      if (!wanted) return;
      if (!data) return setPhoto({ code: errorCode(error), text: apiErrorText(t, errorCode(error)) });
      url = URL.createObjectURL(data as Blob);
      setPhoto({ url });
    });
    return () => {
      wanted = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [token, asks, t]);
  return (
    <figure className="space-y-1">
      <figcaption className="text-base font-semibold">{r.gate}</figcaption>
      {photo && "url" in photo ? (
        // eslint-disable-next-line @next/next/no-img-element -- a private photo that lies in this tab only
        <img src={photo.url} alt={r.gate} className="w-full rounded-card border border-line" />
      ) : photo ? <ProblemNotice code={photo.code} text={photo.text} retry={() => { setPhoto(null); setAsks((n) => n + 1); }} /> : <p className="text-lg">{t.waits}</p>}
    </figure>
  );
}

/** The two answers. The number of a press is kept until an answer to it has come: the same
 * press sent again is not a second try. */
function AtTheDoor({ token, lang, t, contact, delivery, done, ended }: { token: string; lang: Locale; t: RiderWords; contact: string | null; delivery: Delivery; done: (view: View) => void; ended: (error: unknown) => void }) {
  const r = t.rider;
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  // What MarkX said of the last wrong code, until the page has been read again: staff may have
  // given the buyer a new code meanwhile.
  const [tries, setTries] = useState<{ page: Delivery; left: number } | null>(null);
  const left = tries?.page === delivery ? tries.left : delivery.attempts_left;
  const [told, setProblem] = useState<(Problem & { of: "code" | "reason"; page: Delivery }) | null>(null);
  // What was said of the page before says nothing of this one.
  const problem = told?.page === delivery ? told : null;
  /** The code field has just come back: the keyboard with it. */
  const [back, setBack] = useState(false);
  const [press] = useState(() => sendOnce());
  const answer = async (of: "code" | "reason", call: () => Promise<{ data?: View; error?: unknown }>) => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    const { data, error } = await call();
    setBusy(false);
    if (data) return done(data);
    const code = errorCode(error);
    if (code !== "network_unavailable" && code !== "server_unavailable" && code !== "rate_limited") press.arrived();
    if (code === "rider_link_ended") return ended(error);
    const more = (error as { error?: { details?: { attempts_left?: number } } }).error?.details?.attempts_left;
    if (more !== undefined || code === "handover_code_locked") setTries({ page: delivery, left: more ?? 0 });
    setProblem({ of, code, page: delivery, text: code === "handover_code_wrong" ? fill(r.wrong, { left: more ?? 0 }) : code === "handover_code_locked" ? r.locked : apiErrorText(t, code) });
  };
  const handOver = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("code") ?? "").trim();
    const body = { token, code, press: press.keyFor(code) };
    void answer("code", () => browserApi.POST("/api/v1/rider/handed-over", { params: { query: { lang } }, body }));
  };
  const didNotWork = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const reason = String(new FormData(event.currentTarget).get("reason")) as Reason;
    void answer("reason", () => browserApi.POST("/api/v1/rider/did-not-work", { params: { query: { lang } }, body: { token, reason } }));
  };
  const newCode = () => void answer("code", async () => {
    const asked = await browserApi.POST("/api/v1/rider/look", { params: { query: { lang } }, body: { token } });
    setBack(true);
    const now = asked.data?.delivery;
    if (now && !now.attempts_left) setProblem({ of: "code", code: "handover_code_locked", text: r.notYet, page: now });
    return asked;
  });
  const said = (of: "code" | "reason") => problem?.of === of ? <ProblemNotice code={problem.code} text={problem.text} retry="submit" busy={busy} className="text-lg font-bold text-clay" /> : null;
  return (
    <section className={BOX} aria-labelledby="door">
      <h2 id="door" className={TITLE}>{r.door}</h2>
      {left > 0 ? (
        <form method="post" className="space-y-3" onSubmit={handOver}>
          <p className="text-lg">{r.doorLead}</p>
          <label className="block space-y-1">
            <span className="text-lg font-semibold">{r.code}</span>
            <input name="code" required autoFocus={back} inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="off" className="min-h-16 w-full rounded-card border-2 border-slate bg-white px-2 text-center text-3xl font-bold tracking-[0.3em]" />
          </label>
          {said("code")}
          <button type="submit" disabled={busy} className={GREEN}>{r.handedOver}</button>
        </form>
      ) : <><p role="alert" className="text-lg font-bold text-clay">{r.locked}</p>{problem?.of === "code" && problem.text !== r.locked ? <ProblemNotice code={problem.code} text={problem.text} className="text-lg font-bold text-clay" /> : null}<button type="button" disabled={busy} onClick={newCode} className={WHITE}>{r.newCode}</button></>}
      <p className="text-lg wrap-anywhere">{contact ? fill(r.noCode, { contact }) : r.noCodeHelp}</p>
      {open ? (
        <form method="post" className="space-y-3 border-t-2 border-line pt-3" onSubmit={didNotWork}>
          <fieldset className="min-w-0 space-y-2">
            <legend className="pb-1 text-lg font-semibold">{r.why}</legend>
            {RIDER_REASONS.map((reason, at) => (
              <label key={reason} className="flex min-h-14 cursor-pointer items-center gap-3 rounded-card border-2 border-line px-3 py-2 text-lg has-checked:border-highland has-checked:bg-mint">
                <input type="radio" name="reason" value={reason} required autoFocus={at === 0} className="h-6 w-6 shrink-0" />
                <span className="min-w-0 wrap-anywhere">{r[reason]}</span>
              </label>
            ))}
          </fieldset>
          {said("reason")}
          <button type="submit" disabled={busy} className={`${BIG} border-transparent bg-clay text-white`}>{r.sendWhy}</button>
          <button type="button" disabled={busy} onClick={() => setOpen(false)} className={WHITE}>{r.back}</button>
        </form>
      ) : (
        <button type="button" disabled={busy} onClick={() => { setProblem(null); setOpen(true); }} className={`${BIG} border-clay bg-white text-clay`}>{r.didNotWork}</button>
      )}
    </section>
  );
}
