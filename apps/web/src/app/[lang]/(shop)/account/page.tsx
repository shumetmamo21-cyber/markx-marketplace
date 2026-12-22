import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { AddAddress, CancelRecovery, DataRequestForm, GatePhoto, MarkNotificationsRead, ProfileForm, RemoveAddress, SignOutEverywhere } from "@/components/AccountForms";
import { AddEmailForm, ChangePasswordForm, SendConfirmation } from "@/components/EmailSettings";
import { SignOutButton } from "@/components/SignOutButton";
import { TelegramConnection } from "@/components/TelegramConnection";
import { serverApi } from "@/lib/api/server";
import { shownAs } from "@/lib/email-sign-in";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { describeNotification } from "@/lib/notifications";
import { getEmailOffer, getMe, getSignInMethods } from "@/lib/session";
import { zonesWithAreas } from "@/lib/zones";

export const metadata: Metadata = { robots: { index: false } };

const NEWEST = 10;

// The buyer's account (blueprint I.5): name and language, saved addresses,
// messages from MarkX, how they sign in (email and password, D-119), their
// Telegram connection (D-093), their data (H.5) and signing out everywhere.
// Someone without a shop is offered "Become a seller" (D-118).
export default async function AccountPage({ params }: PageProps<"/[lang]/account">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const me = await getMe();
  if (!me) redirect(`/${lang}/sign-in?next=/${lang}/account`);
  const t = await getMessages(lang);
  const api = await serverApi();
  const [addresses, zones, notifications, requests, telegram, methods, offer] = await Promise.all([
    api.GET("/api/v1/me/addresses", {}),
    api.GET("/api/v1/delivery/zones", {}),
    api.GET("/api/v1/me/notifications", {}),
    api.GET("/api/v1/me/data-requests", {}),
    api.GET("/api/v1/me/telegram", {}),
    getSignInMethods(),
    getEmailOffer(),
  ]);
  const a = t.account;
  const e = t.email;
  const text = { account: t.account, apiErrors: t.apiErrors };
  const emailText = { email: e, apiErrors: t.apiErrors };
  // The API says it for this person only: not before the address is confirmed,
  // never for MarkX staff, and not while this server sends no email (D-122).
  const emailRecovery = me.email_recovery === true;
  const messages = notifications.data ?? [];
  const Message = ({ n }: { n: (typeof messages)[number] }) => {
            const shown = describeNotification(t, lang, n);
            return (
              <li className={`rounded-card border bg-white p-3 ${n.read_at ? "border-line" : "border-highland"}`}>
                <p className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-semibold">{!n.read_at ? <><span className="mr-2 rounded-full bg-mint px-2 py-0.5 text-xs font-bold text-pine">{a.unread}</span>{" "}</> : null}{shown.text}</span>
                  <span className="text-sm text-slate">{formatDateTime(n.created_at, lang)}</span>
                </p>
                {shown.href ? <Link href={shown.href} className="inline-flex min-h-12 items-center text-sm font-semibold underline">{a.open}</Link> : null}
              </li>
            );
          };
  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <header className="space-y-2">
        <h1 className="text-2xl font-extrabold">{a.title}</h1>
        <p className="break-words">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p>
        <p className="flex flex-wrap gap-3">
          <Link href={`/${lang}/orders`} className="inline-flex min-h-12 items-center rounded-card bg-highland text-white px-5 font-bold">{t.nav.orders}</Link>
          <Link href={`/${lang}/reviews`} className="inline-flex min-h-12 items-center rounded-card border border-highland px-4 font-semibold">{t.reviews.mine}</Link>
          {me.sellers.length ? <Link href={`/${lang}/seller`} className="inline-flex min-h-12 items-center rounded-card border border-highland px-4 font-semibold">{a.myShop}</Link> : null}
          <SignOutButton label={t.auth.signOut} home={`/${lang}`} />
        </p>
      </header>

      {/* A recovery code MarkX staff made waits to start working (D-119, review
          D2): the warning above every page leads here, where the owner stops it. */}
      {me.recovery_pending ? (
        <div id="recovery" className="space-y-3 rounded-card border-2 border-clay bg-white p-4">
          <p>{a.recoveryAsked}</p>
          <CancelRecovery t={text} />
        </div>
      ) : null}

      {me.sellers.length ? null : (
        <section aria-labelledby="sell" className="space-y-2 rounded-card border border-line bg-mint p-4">
          <h2 id="sell" className="text-xl font-bold">{a.sellTitle}</h2>
          <p className="text-slate">{a.sellLead}</p>
          <Link href={`/${lang}/seller`} prefetch={false} className="inline-flex min-h-12 items-center rounded-card bg-highland px-5 font-bold text-white hover:bg-pine">{a.becomeSeller}</Link>
        </section>
      )}

      <section aria-labelledby="messages" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="messages" className="text-xl font-bold">{a.notificationsTitle}</h2>
          {messages.some((n) => !n.read_at) ? <MarkNotificationsRead t={text} /> : null}
        </div>
        {messages.length === 0 ? <p className="text-slate">{a.notificationsNone}</p> : null}
        <ul className="space-y-2">
          {messages.slice(0, NEWEST).map((n) => <Message key={n.id} n={n} />)}
        </ul>
        {messages.length > NEWEST ? (
          <details>
            <summary className="flex min-h-12 cursor-pointer items-center font-semibold underline">{fill(a.olderMessages, { count: messages.length - NEWEST })}</summary>
            <ul className="space-y-2">{messages.slice(NEWEST).map((n) => <Message key={n.id} n={n} />)}</ul>
          </details>
        ) : null}
      </section>

      {/* Email and password, or Telegram, on one account (D-119). An address is
          "not yet confirmed" until the person opens the link MarkX emails to
          it (D-122); while this server sends no email, the page says so. */}
      <section id="sign-in-ways" aria-labelledby="sign-in-ways-title" className="space-y-3 rounded-card border border-line bg-white p-4">
        <h2 id="sign-in-ways-title" className="text-xl font-bold">{e.sectionTitle}</h2>
        {me.email ? (
          <>
            <p className="flex flex-wrap items-center gap-2">
              <span className="break-all">{fill(e.yourEmail, { email: me.email })}</span>
              <span className="rounded-full bg-mint px-2 py-0.5 text-xs font-bold text-pine">{me.email_confirmed ? e.confirmed : e.notConfirmed}</span>
            </p>
            {me.email_confirmed ? null : <p className="text-sm text-slate">{offer.on ? e.confirmWhy : e.notConfirmedWhy}</p>}
            {offer.on && !me.email_confirmed ? <SendConfirmation lang={lang} t={emailText} hours={offer.confirm_hours} /> : null}
            {/* "Forgot it?" names Telegram only where it opens this same account:
                its Telegram connected, on a server that has Telegram. Otherwise
                a Telegram sign-in would make a second account (D-119). */}
            {me.has_password ? <ChangePasswordForm lang={lang} t={emailText} minLength={methods.password_min_length} needsCurrent={me.password_change_needs_current ?? true} telegramRecovery={telegram.data?.available === true && telegram.data.state === "connected"} emailRecovery={emailRecovery} /> : null}
          </>
        ) : (
          <>
            <p className="text-slate">{e.withTelegramOnly}</p>
            <h3 className="font-bold">{e.addTitle}</h3>
            <AddEmailForm lang={lang} t={emailText} minLength={methods.password_min_length} />
          </>
        )}
        {/* How to recover the account: by email once the address is confirmed
            (D-122); else Telegram where this server can connect it, MarkX
            support where it cannot. */}
        {emailRecovery ? <p className="text-sm text-slate">{e.confirmDoneLead}</p> : telegram.data?.available ? (
          telegram.data.state !== "connected" ? <p className="text-sm text-slate">{e.telegramForRecovery}</p> : null
        ) : (
          <p className="text-sm text-slate">{e.staffForRecovery}</p>
        )}
      </section>

      {/* After a recovery with a staff code (P-119-20) or a link by email (P-122-9), no Telegram account is connected for a while. */}
      {me.telegram_connect_blocked_until ? (
        <p className="rounded-card border border-line bg-mint p-3 text-sm" data-telegram-wait="">{fill(a.telegramWaitUntil, { time: formatDateTime(me.telegram_connect_blocked_until, lang) })}</p>
      ) : null}
      {telegram.data ? <TelegramConnection initial={telegram.data} lang={lang} t={text} /> : null}

      <section aria-labelledby="profile" className="space-y-3 rounded-card border border-line bg-white p-4">
        <h2 id="profile" className="text-xl font-bold">{a.profileTitle}</h2>
        <ProfileForm name={me.name ?? null} language={me.language} t={text} />
      </section>

      <section aria-labelledby="addresses" className="space-y-3">
        <h2 id="addresses" className="text-xl font-bold">{a.addressesTitle}</h2>
        {(addresses.data ?? []).length === 0 ? <p className="text-slate">{a.addressesNone}</p> : null}
        <ul className="space-y-2">
          {(addresses.data ?? []).map((address) => (
            <li key={address.id} className="space-y-1 rounded-card border border-line bg-white p-3">
              <p className="font-semibold">{address.recipient_name} · {address.phone}</p>
              <p className="text-sm">{lang === "am" ? address.area_name_am : address.area_name_en} · {address.landmark}</p>
              {address.driver_notes ? <p className="text-sm text-slate">{address.driver_notes}</p> : null}
              <RemoveAddress addressId={address.id} t={text} />
              <GatePhoto addressId={address.id} url={address.gate_photo_url ?? null} landmark={address.landmark} t={text} />
            </li>
          ))}
        </ul>
        <details className="rounded-card border border-line bg-white p-4">
          <summary className="flex min-h-12 cursor-pointer items-center font-semibold">{a.addressAdd}</summary>
          <AddAddress lang={lang} zones={zonesWithAreas(zones.data ?? [])} t={{ checkout: t.checkout, apiErrors: t.apiErrors }} />
        </details>
      </section>

      <section aria-labelledby="privacy" className="space-y-3 rounded-card border border-line bg-white p-4">
        <h2 id="privacy" className="text-xl font-bold">{a.privacyTitle}</h2>
        <p className="text-sm text-slate">{a.privacyLead}</p>
        {(requests.data ?? []).length ? (
          <ul className="space-y-1 text-sm">
            {(requests.data ?? []).map((request) => (
              <li key={request.id}>
                {codeLabel(t, "dataRequestKind", request.kind)} · {codeLabel(t, "dataRequestStatus", request.status)} · {formatDateTime(request.created_at, lang)}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm">{a.requestsNone}</p>
        )}
        <DataRequestForm t={text} kinds={t.labels.dataRequestKind} />
      </section>

      <section aria-labelledby="security" className="space-y-2">
        <h2 id="security" className="text-xl font-bold">{a.securityTitle}</h2>
        <p className="text-sm text-slate">{a.signOutEverywhereHint}</p>
        <SignOutEverywhere home={`/${lang}`} t={text} />
      </section>
    </div>
  );
}
