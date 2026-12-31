import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Leaving } from "@/components/Leaving";
import { NeedsScript } from "@/components/NeedsScript";
import { Note } from "@/components/Note";
import { Notices } from "@/components/Notices";
import { PageLink } from "@/components/PageLink";
import { found } from "@/lib/api/found";
import type { components } from "@/lib/api/schema";
import { serverApi } from "@/lib/api/server";
import { askWords } from "@/lib/ask-again";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale, type Locale, type Messages } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { titled } from "@/lib/title";
import { BUTTON, CARD, HEADING, LINK } from "@/lib/ui";

type State = components["schemas"]["LeavingOut"];
type Link = { id: string; expires: number; signature: string; code: string };

/** An order without an account: its own link, as the order's page hands it over. */
function linkOf(raw: Record<string, string | string[] | undefined>): Link | null {
  const one = (name: string) => (Array.isArray(raw[name]) ? raw[name][0] : raw[name]) ?? "";
  const expires = Number.parseInt(one("expires"), 10);
  return one("order") && Number.isFinite(expires) && one("signature").length >= 20
    ? { id: one("order"), expires, signature: one("signature"), code: /^[A-Z0-9-]{4,20}$/.test(one("code")) ? one("code") : "" }
    : null;
}

export async function generateMetadata({ params, searchParams }: PageProps<"/[lang]/delete-account">): Promise<Metadata> {
  const title = await titled(params, (t) => t.leaving.title);
  // The address of a guest's order is the order: nobody else gets it (D-048).
  return linkOf(await searchParams) ? { ...title, robots: { index: false, follow: false }, referrer: "no-referrer" } : title;
}

/** What must be done first, each with the way there. */
function First({ state, going, lang, l, link }: { state: State; going: boolean; lang: Locale; l: Messages["leaving"]; link: Link | null }) {
  const orderAt = (id: string) => link ? `/${lang}/track/${link.id}?expires=${link.expires}&signature=${link.signature}` : `/${lang}/orders/${id}`;
  const rows = [
    ...(state.orders ?? []).map((one) => ({ href: orderAt(one.id), text: fill(l.openOrder, { code: one.code }) })),
    ...(state.problems ?? []).map((one) => ({ href: one.seller_id ? `/${lang}/seller/${one.seller_id}/orders/${one.id}` : orderAt(one.id), text: fill(l.openProblem, { code: one.code }) })),
    ...(state.shops ?? []).map((one) => ({ href: `/${lang}/seller/${one.id}#close`, text: fill(l.openShop, { shop: one.name }) })),
    ...(state.bills ?? []).map((one) => ({ href: `/${lang}/seller/${one.seller_id}/bills`, text: l.openBill })),
  ];
  if (!rows.length && !state.staff) return null;
  return (
    <Note as="section" aria-labelledby="first" className="space-y-2">
      <h2 id="first" className={HEADING}>{going ? l.waitsTitle : l.firstTitle}</h2>
      {state.staff ? <p>{l.staff}</p> : null}
      <ul>{rows.map((row, index) => <li key={index}><PageLink href={row.href} className={LINK}>{row.text}</PageLink></li>)}</ul>
    </Note>
  );
}

function List({ id, title, points }: { id: string; title: string; points: string[] }) {
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h2 id={id} className={HEADING}>{title}</h2>
      <ul className="list-disc space-y-1 pl-5">{points.map((point) => <li key={point}>{point}</li>)}</ul>
    </section>
  );
}

// Deleting the own account (D-204): the one page that does it, on the site and in the app, signed in
// or not (Google asks for an address that works without the app). It says what goes and what stays
// before anything is pressed. With an order's own link it does the same for that order.
export default async function DeleteAccountPage({ params, searchParams }: PageProps<"/[lang]/delete-account">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const l = t.leaving;
  const link = linkOf(await searchParams);
  const api = await serverApi();
  const me = link ? null : await getMe();
  const state = link
    ? found(await api.GET("/api/v1/track/{order_id}/deletion", { params: { path: { order_id: link.id }, query: { expires: link.expires, signature: link.signature } } }))
    : me ? found(await api.GET("/api/v1/me/deletion")) : null;
  const going = Boolean(state?.goes_at);
  const days = String(state?.wait_days ?? 7);
  const when = state?.goes_at ? formatDateTime(state.goes_at, lang) : "";
  const inTheWay = Boolean(state && (state.staff || state.orders?.length || state.problems?.length || state.bills?.length || state.shops?.length));
  const words = link
    ? { button: l.orderButton, ask: fill(l.orderAsk, { days }), yes: l.yes, no: l.no, keep: l.orderKeep, asked: l.asked, kept: l.orderKept }
    : { button: l.button, ask: fill(l.ask, { days }), yes: l.yes, no: l.no, keep: l.keep, asked: l.asked, kept: l.kept };
  const again = askWords(t, "all");
  const proof = { ...again, lead: `${l.proof} ${t.askAgain.holds}`, signInLead: `${l.proof} ${t.askAgain.signInLead}` };
  const signIn = `/${lang}/sign-in?next=${encodeURIComponent(`/${lang}/delete-account`)}`;
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <header className="space-y-2">
        <h1 className="text-2xl font-extrabold">{link ? fill(l.orderTitle, { code: link.code }) : l.title}</h1>
        <p className="text-slate">{fill(link ? l.orderLead : l.lead, { days })}</p>
      </header>
      <NeedsScript words={t.cart.needsScript} />
      {state ? (
        <Notices>
          {going ? (
            <section aria-labelledby="going" className={`${CARD} space-y-2 p-5`}>
              <h2 id="going" className={HEADING}>{link ? l.orderGoingTitle : l.goingTitle}</h2>
              <p>{fill(link ? l.orderGoing : l.going, { date: when })}</p>
              <Leaving going order={link ?? undefined} words={words} proof={proof} signIn={signIn} t={{ apiErrors: t.apiErrors }} />
            </section>
          ) : null}
          <First state={state} going={going} lang={lang} l={l} link={link} />
        </Notices>
      ) : null}
      {link ? null : (
        <>
          <List id="goes" title={l.goesTitle} points={[l.goes1, l.goes2, l.goes3, l.goes4, l.goes5]} />
          <List id="stays" title={l.staysTitle} points={[l.stays1, l.stays2]} />
          <List id="after" title={l.afterTitle} points={[l.after1, l.after2, l.after3]} />
          <p className="text-sm text-slate">{l.backups}</p>
        </>
      )}
      {state && !going && !inTheWay ? <Notices><Leaving going={false} order={link ?? undefined} words={words} proof={proof} signIn={signIn} t={{ apiErrors: t.apiErrors }} /></Notices> : null}
      {link ? <PageLink href={`/${lang}/track/${link.id}?expires=${link.expires}&signature=${link.signature}`} className={LINK}>{l.orderBack}</PageLink> : null}
      {link || me ? null : (
        <>
          <section aria-labelledby="with-account" className={`${CARD} space-y-3 p-5`}>
            <h2 id="with-account" className={HEADING}>{l.signInTitle}</h2>
            <p>{l.signInLead}</p>
            <PageLink href={signIn} className={BUTTON}>{l.signIn}</PageLink>
          </section>
          <section aria-labelledby="without-account" className={`${CARD} space-y-3 p-5`}>
            <h2 id="without-account" className={HEADING}>{l.guestTitle}</h2>
            <p>{l.guestLead}</p>
            <PageLink href={`/${lang}/lost-order`} className={LINK}>{l.guestFind}</PageLink>
          </section>
        </>
      )}
    </div>
  );
}
