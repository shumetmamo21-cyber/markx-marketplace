import { notFound, redirect } from "next/navigation";
import type { ReactNode } from "react";

import { CancelRecovery, DataRequestForm, GatePhoto, MarkNotificationsRead, MessageLanguageForm, NameForm, RemoveAddress, SignOutEverywhere, TakePlaceAway } from "@/components/AccountForms";
import { AddressFold } from "@/components/AddressFold";
import { AddEmailForm, ChangePasswordForm, CorrectEmailForm, SendConfirmation } from "@/components/EmailSettings";
import { FoldTitle } from "@/components/Fold";
import { Icon } from "@/components/Icon";
import { JustDone } from "@/components/JustDone";
import { LanguageChoice } from "@/components/LanguageChoice";
import { Note } from "@/components/Note";
import { Notices } from "@/components/Notices";
import { NotLoaded } from "@/components/NotLoaded";
import { PhoneLate } from "@/components/phone/PhoneLate";
import { PhoneAsk } from "@/components/phone/PhoneAsk";
import { PageLink } from "@/components/PageLink";
import { type Place, Rows } from "@/components/Rows";
import { SignOutButton } from "@/components/SignOutButton";
import { TelegramConnection } from "@/components/TelegramConnection";
import { TelegramOff } from "@/components/TelegramOffLate";
import { accountHref, accountSignIn, accountView, initialOf, showsMenu, showsPart } from "@/lib/account-parts";
import { accountErrors, accountWords, addressWords } from "@/lib/account-words";
import { tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { addEmailWords, settingsWords, shownAs } from "@/lib/email-sign-in";
import { formatDateTime } from "@/lib/format";
import { myPlace } from "@/lib/here";
import { fill, isLocale } from "@/lib/i18n";
import { BACK, BELL, BOX, GLOBE, HELP, LOCK, NEXT, PENCIL, PEOPLE, PERSON, PIN, RECEIPT, SHIELD, SHOP, STAR } from "@/lib/icons";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { describeNotification } from "@/lib/notifications";
import { getEmailOffer, getSignInMethods, getSignedIn } from "@/lib/session";
import { openShop } from "@/lib/shops";
import { telegramOffWords } from "@/lib/telegram-off-words";
import { titled } from "@/lib/title";
import { BADGE, BUTTON, CARD, HEADING, LINK } from "@/lib/ui";
import { placeOf } from "@/lib/place";
import { finderWords } from "@/lib/place-words";

export async function generateMetadata({ params, searchParams }: PageProps<"/[lang]/account">) {
  const view = accountView((await searchParams).show);
  return titled(params, ({ account: a }) => ({
    all: a.title, menu: a.title, profile: a.profileTitle, addresses: a.addressesTitle, security: a.signInAndSecurity, messages: a.notificationsTitle, language: a.languageTitle, help: a.helpTitle,
  })[view]);
}

const NEWEST = 10;
/** So many messages at first, and with each "more" (D-193). */
const MESSAGES = 50;

const nothing = Promise.resolve({ data: undefined });

/** One of the three ways into the orders, with how many wait there. */
function OrdersTile({ href, icon, label, count }: { href: string; icon: string; label: string; count?: number }) {
  return (
    <li>
      <PageLink href={href} className="group flex min-h-20 flex-col items-center justify-start gap-1 rounded-card px-1 py-2 text-center hover:bg-mist">
        <span className="relative grid h-10 w-10 place-items-center text-highland">
          <Icon d={icon} className="h-7 w-7" />
          {count ? <span className="absolute -right-1 -top-1 min-w-5 rounded-full bg-highland px-1 text-center text-xs font-bold text-white">{count}</span> : null}
        </span>
        <span className="text-sm font-semibold group-hover:underline">{label}</span>
      </PageLink>
    </li>
  );
}

/** A part's own heading: the page's title where the part stands alone, one
 * of several under the menu. */
function PartTitle({ id, menu, children }: { id: string; menu: boolean; children: ReactNode }) {
  return menu ? <h2 id={id} className={HEADING}>{children}</h2> : <h1 id={id} className="text-2xl font-extrabold wrap-anywhere">{children}</h1>;
}

// The buyer's account (blueprint I.5), organized like those of the big shops
// (D-124): who is signed in, their orders, and a short list of places to go.
// Each place is this page with one part of it alone (`lib/account-parts.ts`);
// the page's plain address has them all, one after the other, for the links
// that lead to a part of it. Someone without a shop is offered "Become a
// seller" (D-118).
export default async function AccountPage({ params, searchParams }: PageProps<"/[lang]/account">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const query = await searchParams;
  const view = accountView(query.show);
  const many = askedMore(query.more, MESSAGES);
  const me = await getSignedIn();
  if (!me) redirect(accountSignIn(lang, view));
  const t = await getMessages(lang);
  const api = await serverApi();
  const menu = showsMenu(view);
  const security = showsPart(view, "security");
  // Only what this view shows is asked for.
  const [addresses, mine, notifications, requests, telegram, removal, methods, offer, waiting, toReview, news] = await Promise.all([
    menu || showsPart(view, "addresses") ? api.GET("/api/v1/me/addresses", {}) : nothing,
    myPlace(),
    showsPart(view, "messages") ? api.GET("/api/v1/me/notifications", { params: { query: { limit: many + 1 } } }) : nothing,
    showsPart(view, "help") ? api.GET("/api/v1/me/data-requests", {}) : nothing,
    security ? api.GET("/api/v1/me/telegram", {}) : nothing,
    security ? api.GET("/api/v1/me/telegram/removal", {}) : nothing,
    security ? getSignInMethods() : null,
    security ? getEmailOffer() : null,
    menu ? api.GET("/api/v1/me/orders/count", {}) : nothing,
    menu ? api.GET("/api/v1/me/reviews/pending", { params: { query: { lang } } }) : nothing,
    // Whether a phone can say yes to news, and how they come now (D-203).
    showsPart(view, "messages") ? tried(api.GET("/api/v1/me/news", {})) : null,
  ]);
  const a = t.account;
  const e = t.email;
  const noTelegram = telegram.data?.available === false && telegram.data.state !== "connected";
  // Whoever has none reads nothing of taking it off, and the page does not carry its words.
  const takesOff = Boolean(removal.data && (removal.data.open || (!noTelegram && removal.data.has_telegram)));
  const apiErrors = accountErrors(t, takesOff);
  const text = { account: accountWords(t.account), apiErrors };
  // What connecting Telegram, or adding an email address, needs now (D-130).
  const proof = me.proof_needed ?? "none";
  const signInAgain = accountSignIn(lang, view);
  const emailText = { email: settingsWords(e), apiErrors };
  // The API says it for this person only: not before the address is confirmed,
  // never for MarkX staff, and not while this server sends no email (D-122).
  const emailRecovery = me.email_recovery === true;
  // Undefined is "could not be read", which is never shown as "none".
  const messages = notifications.data?.slice(0, many);
  // All of them, also those older than the newest the API lists.
  const unread = me.unread_notifications;
  const saved = addresses.data?.length;
  const Message = ({ n }: { n: NonNullable<typeof messages>[number] }) => {
    const shown = describeNotification(t, lang, n);
    const look = `flex items-center gap-3 rounded-card border bg-white p-4 ${n.read_at ? "border-line" : "border-highland"}`;
    const words = (
      <span className="min-w-0 flex-1 space-y-1">
        <span className="block font-semibold group-hover:underline">{!n.read_at ? <><span className={`mr-2 ${BADGE}`}>{a.unread}</span>{" "}</> : null}{shown.text}</span>
        <span className="block text-sm text-slate">{formatDateTime(n.created_at, lang)}</span>
      </span>
    );
    return (
      // The whole message leads to what it is about.
      <li>{shown.href ? <PageLink href={shown.href} className={`group ${look} hover:border-highland`}>{words}<Icon d={NEXT} className="h-4 w-4 text-slate" /></PageLink> : <div className={look}>{words}</div>}</li>
    );
  };
  const places: Place[] = [
    { href: accountHref(lang, "addresses"), icon: PIN, title: a.addressesTitle, note: saved === undefined ? null : saved === 0 ? a.addressNone : saved === 1 ? a.addressOne : fill(a.addressMany, { count: saved }) },
    { href: accountHref(lang, "security"), icon: LOCK, title: a.signInAndSecurity, note: a.signInAndSecurityNote },
    { href: accountHref(lang, "messages"), icon: BELL, title: a.notificationsTitle, note: unread ? null : a.newMessagesNone, mark: unread ? fill(a.newMessages, { count: unread }) : null },
    { href: accountHref(lang, "language"), icon: GLOBE, title: a.languageTitle, note: lang === "am" ? t.menu.amharic : t.menu.english },
    ...me.sellers.map((shop) => ({
      href: `/${lang}/seller/${shop.seller_id}`,
      icon: SHOP,
      title: a.sellerCentre,
      note: shop.status === "closed" ? `${shop.trade_name} · ${shop.review_state === "rejected" ? codeLabel(t, "reviewState", shop.review_state) : codeLabel(t, "sellerStatus", shop.status)}` : shop.trade_name,
    })),
    ...(openShop(me.sellers) ? [] : [{ href: `/${lang}/seller`, icon: SHOP, title: a.becomeSeller, note: a.sellNote }]),
    { href: accountHref(lang, "help"), icon: HELP, title: a.helpTitle, note: a.helpNote },
  ];

  const box = `${CARD} space-y-3 p-4`;

  return (
    <div className={`mx-auto space-y-4 ${view === "menu" ? "max-w-5xl" : "max-w-3xl"}`}>
      {menu ? (
        <header className="space-y-4">
          <h1 className="text-2xl font-extrabold">{a.title}</h1>
          <div className="flex flex-wrap items-center gap-4 rounded-card bg-mint p-4">
            <span aria-hidden="true" className="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-pine text-2xl font-extrabold text-white">
              {initialOf(me.name) || <Icon d={PERSON} className="h-7 w-7" />}
            </span>
            <div className="min-w-0 flex-1 basis-36">
              {me.name ? <p className="break-words text-lg font-bold">{me.name}</p> : null}
              <p className="break-words text-sm">{fill(t.auth.signedInAs, { who: shownAs(me) })}</p>
            </div>
            <PageLink href={accountHref(lang, "profile")} aria-label={a.editName} className="grid min-h-12 min-w-12 shrink-0 place-items-center rounded-full bg-white text-highland hover:text-pine">
              <Icon d={PENCIL} />
            </PageLink>
          </div>
        </header>
      ) : (
        <PageLink href={accountHref(lang, "menu")} className={LINK}>
          <Icon d={BACK} className="h-4 w-4" />
          {a.title}
        </PageLink>
      )}

      <JustDone what="left-shop" words={t.seller.left} />

      {/* A recovery code MarkX staff made waits to start working (D-119, review
          D2): the warning above every page leads here, where the owner stops it. */}
      <Notices>
        {me.recovery_pending ? (
          <Note tone="problem" strong id="recovery" className="space-y-3">
            <p>{a.recoveryAsked}</p>
            <CancelRecovery t={text} />
          </Note>
        ) : null}
      </Notices>

      {menu ? (
        <>
          <div className={`${CARD} space-y-1 p-3`}>
            <h2 className={`${HEADING} px-1`}>{t.nav.orders}</h2>
            <ul className="grid grid-cols-3 gap-1">
              <OrdersTile href={`/${lang}/orders?show=to_receive`} icon={BOX} label={a.toReceive} count={waiting.data?.to_receive} />
              <OrdersTile href={`/${lang}/reviews`} icon={STAR} label={a.toReview} count={toReview.data?.length} />
              <OrdersTile href={`/${lang}/orders`} icon={RECEIPT} label={a.allOrders} />
            </ul>
          </div>
          <nav aria-label={a.parts}><Rows places={places} /></nav>
        </>
      ) : null}

      {showsPart(view, "profile") ? (
        <section aria-labelledby="profile" className="space-y-3">
          <PartTitle menu={menu} id="profile">{a.profileTitle}</PartTitle>
          <div className={box}><NameForm name={me.name ?? null} t={text} /></div>
        </section>
      ) : null}

      {showsPart(view, "addresses") ? (
        <section aria-labelledby="addresses" className="space-y-3">
          <PartTitle menu={menu} id="addresses">{a.addressesTitle}</PartTitle>
          <Notices>
            {saved === undefined ? <NotLoaded t={t} /> : saved === 0 ? <p className="text-slate">{a.addressesNone}</p> : null}
            <ul className="space-y-3">
              {(addresses.data ?? []).map((address) => (
                <li key={address.id} className={`${CARD} space-y-2 p-4`}>
                  <div className="flex gap-3">
                    <Icon d={PIN} className="mt-0.5 h-5 w-5 text-highland" />
                    <div className="min-w-0 space-y-1">
                      <p className="font-semibold">{[address.recipient_name, address.phone, address.phone2].filter(Boolean).join(" · ")}</p>
                      <p className="text-sm">{lang === "am" ? address.area_name_am : address.area_name_en} · {address.landmark}</p>
                      {address.driver_notes ? <p className="text-sm text-slate">{address.driver_notes}</p> : null}
                    </div>
                  </div>
                  {placeOf(address) ? <TakePlaceAway addressId={address.id} t={text} /> : null}
                  <RemoveAddress addressId={address.id} t={text} />
                  <GatePhoto addressId={address.id} url={address.gate_photo_url ?? null} landmark={address.landmark} open={view === "all"} t={text} />
                </li>
              ))}
            </ul>
            <AddressFold title={a.addressAdd} open={view !== "all" && saved === 0} lang={lang} next={accountHref(lang, "addresses")} mine={mine} t={{ checkout: addressWords(t.checkout), place: t.place, town: finderWords(t.town), apiErrors }} />
          </Notices>
        </section>
      ) : null}

      {security && methods && offer ? (
        <>
          {view === "security" ? <h1 className="text-2xl font-extrabold">{a.signInAndSecurity}</h1> : null}
          {/* Email and password, or Telegram, on one account (D-119). An address is
              "not yet confirmed" until the person opens the link MarkX emails to
              it (D-122); while this server sends no email, the page says so. */}
          <section id="sign-in-ways" aria-labelledby="sign-in-ways-title" className={box}>
            <h2 id="sign-in-ways-title" className={HEADING}>{e.sectionTitle}</h2>
            <Notices>
              {me.email ? (
                <>
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="break-all">{fill(e.yourEmail, { email: me.email })}</span>
                    <span className={BADGE}>{me.email_confirmed ? e.confirmed : e.notConfirmed}</span>
                  </p>
                  {/* A corrected address waits until its link is opened (D-128). */}
                  {me.new_email ? <Note tone="ask" className="text-sm wrap-anywhere" data-new-email="">{fill(e.waitingFor, { email: me.new_email })}</Note> : null}
                  {me.email_confirmed || me.new_email ? null : <p className="text-sm text-slate">{offer.on ? e.confirmWhy : e.notConfirmedWhy}</p>}
                  {offer.on && !me.email_confirmed ? <SendConfirmation lang={lang} t={emailText} hours={offer.confirm_hours} corrected={Boolean(me.new_email)} /> : null}
                  {offer.on && !me.email_confirmed && me.has_password ? (
                    <details data-correct-email="">
                      <FoldTitle className="text-sm">{e.correctTitle}</FoldTitle>
                      <CorrectEmailForm lang={lang} t={emailText} hours={offer.confirm_hours} old={me.email} />
                    </details>
                  ) : null}
                  {/* "Forgot it?" names Telegram only where it opens this same account:
                      its Telegram connected, on a server that has Telegram. Otherwise
                      a Telegram sign-in would make a second account (D-119). */}
                  {me.has_password ? null : <p className="text-sm text-slate">{t.google.noPassword}</p>}
                  {me.has_password ? <ChangePasswordForm lang={lang} t={emailText} minLength={methods.password_min_length} needsCurrent={me.password_change_needs_current ?? true} telegramRecovery={telegram.data?.available === true && telegram.data.state === "connected"} emailRecovery={emailRecovery} /> : null}
                </>
              ) : (
                <>
                  <p className="text-slate">{e.withTelegramOnly}</p>
                  <h3 className="font-bold">{e.addTitle}</h3>
                  {proof === "none" ? <AddEmailForm lang={lang} t={{ email: addEmailWords(e), apiErrors }} minLength={methods.password_min_length} /> : (
                    <div className="space-y-2" data-sign-in-again="">
                      <p className="text-sm">{a.telegram.signInLead}</p>
                      <SignOutButton label={a.telegram.signInAgain} home={signInAgain} />
                    </div>
                  )}
                </>
              )}
            </Notices>
            {/* With Google (D-205): shown here, changed on a page of its own, which this one has no room for. */}
            {methods.google || me.google ? (
              <p className="flex flex-wrap items-center gap-x-3" data-google-line="">
                <span className="wrap-anywhere">{me.google ? fill(t.google.isConnected, { email: `Google, ${me.google}` }) : t.google.isNot}</span>
                <PageLink href={`/${lang}/google`} className={LINK}>{t.google.manage}</PageLink>
              </p>
            ) : null}
            {/* How to recover the account: by email once the address is confirmed
                (D-122); else Telegram where this server can connect it, MarkX
                support where it cannot. */}
            {emailRecovery ? <p className="text-sm text-slate">{e.confirmDoneLead}</p> : telegram.data?.available ? (
              telegram.data.state !== "connected" ? <p className="text-sm text-slate">{e.telegramForRecovery}</p> : null
            ) : telegram.data ? (
              <p className="text-sm text-slate">{e.staffForRecovery}</p>
            ) : null}
          </section>

          {/* Where Telegram is switched off, whoever has none connected reads nothing of it (D-200).
              After a recovery with a staff code (P-119-20) or a link by email (P-122-9), no Telegram account is connected for a while. */}
          {me.telegram_connect_blocked_until && !noTelegram ? (
            <Note className="text-sm" data-telegram-wait="">{fill(a.telegramWaitUntil, { time: formatDateTime(me.telegram_connect_blocked_until, lang) })}</Note>
          ) : null}
          {/* While one is being taken off for good, no other is connected (D-135). */}
          {removal.data?.open?.status === "waiting" || noTelegram ? null : telegram.data ? <TelegramConnection initial={telegram.data} lang={lang} t={{ ...text, telegramCode: t.telegramCode }} proof={proof} signIn={signInAgain} /> : (
            <section aria-labelledby="telegram" className={box}>
              <h2 id="telegram" className={HEADING}>{a.telegram.title}</h2>
              <NotLoaded t={t} />
            </section>
          )}
          {removal.data && takesOff ? <TelegramOff key={removal.data.open?.status ?? "none"} initial={removal.data} lang={lang} t={{ telegramOff: telegramOffWords(t.telegramOff), apiErrors: text.apiErrors }} /> : null}

          <section aria-labelledby="security" className={box}>
            <h2 id="security" className={HEADING}>{a.securityTitle}</h2>
            <p className="text-sm text-slate">{a.signOutEverywhereHint}</p>
            <SignOutEverywhere home={`/${lang}`} t={text} />
          </section>
        </>
      ) : null}

      {showsPart(view, "messages") ? (
        <section aria-labelledby="messages" className="space-y-3">
          <Notices
            head={
              <div className="flex flex-wrap items-center justify-between gap-2">
                <PartTitle menu={menu} id="messages">{a.notificationsTitle}</PartTitle>
                {unread ? <MarkNotificationsRead t={text} /> : null}
              </div>
            }
          />
          {/* Asked in the part itself. The page with everything has no room for it, and leads there. */}
          {!news?.data?.phone_offered ? null : view === "all" ? <PageLink href={accountHref(lang, "messages")} className={LINK}>{t.phone.title}</PageLink> : <PhoneLate who="buyer" lang={lang}><PhoneAsk who="buyer" by={news.data.by} t={t} /></PhoneLate>}
          {!messages ? <NotLoaded t={t} /> : messages.length === 0 ? <p className="text-slate">{a.notificationsNone}</p> : null}
          <ul className="space-y-2">
            {(messages ?? []).slice(0, NEWEST).map((n) => <Message key={n.id} n={n} />)}
          </ul>
          {!messages || messages.length <= NEWEST ? null : view === "all" ? (
            <PageLink href={accountHref(lang, "messages")} className={LINK}>{fill(a.olderMessages, { count: messages.length - NEWEST })}</PageLink>
          ) : (
            <details open={many > MESSAGES}>
              <FoldTitle>{fill(a.olderMessages, { count: messages.length - NEWEST })}</FoldTitle>
              <ul className="space-y-2">{messages.slice(NEWEST).map((n) => <Message key={n.id} n={n} />)}</ul>
              {(notifications.data?.length ?? 0) > many ? <PageLink href={`${accountHref(lang, "messages")}&more=${many / MESSAGES}`} className={LINK}>{t.home.showMore}</PageLink> : null}
            </details>
          )}
        </section>
      ) : null}

      {showsPart(view, "language") ? (
        <section aria-labelledby="language" className="space-y-3">
          <PartTitle menu={menu} id="language">{a.languageTitle}</PartTitle>
          <div className={box}>
            <div className="space-y-2">
              {menu ? <h3 className="text-sm font-semibold">{a.languagePages}</h3> : <h2 className="text-sm font-semibold">{a.languagePages}</h2>}
              <LanguageChoice lang={lang} names={{ en: t.menu.english, am: t.menu.amharic }} />
            </div>
            <MessageLanguageForm language={me.language} t={text} />
          </div>
        </section>
      ) : null}

      {view === "all" && !openShop(me.sellers) ? (
        <Note as="section" aria-labelledby="sell" className="space-y-2">
          <h2 id="sell" className={HEADING}>{a.sellTitle}</h2>
          <p className="text-slate">{a.sellLead}</p>
          <PageLink href={`/${lang}/seller`} className={BUTTON}>{a.becomeSeller}</PageLink>
        </Note>
      ) : null}

      {showsPart(view, "help") ? (
        <>
          <section aria-labelledby="account-help" className="space-y-3">
            <PartTitle menu={menu} id="account-help">{a.helpTitle}</PartTitle>
            <Rows places={[{ href: `/${lang}/help`, icon: HELP, title: a.helpAnswers }, { href: `/${lang}/help#help-contact`, icon: PEOPLE, title: a.helpContact }, { href: `/${lang}/hidden`, icon: SHIELD, title: t.hidden.title }]} />
          </section>
          <section aria-labelledby="privacy" className={box}>
            <h2 id="privacy" className={HEADING}>{a.privacyTitle}</h2>
            <p className="text-sm text-slate">{a.privacyLead}</p>
            {!requests.data ? <NotLoaded t={t} /> : requests.data.length ? (
              <ul className="space-y-3 text-sm">
                {requests.data.map((request) => (
                  <li key={request.id} className="space-y-1">
                    {codeLabel(t, "dataRequestKind", request.kind)} · {codeLabel(t, "dataRequestStatus", request.status)} · {formatDateTime(request.created_at, lang)}
                    {request.answers?.length ? (
                      <div className="space-y-1 rounded-card border border-line bg-mint p-3">
                        <h3 className="font-semibold">{a.requestAnswers}</h3>
                        {request.answers.map((answer, index) => (
                          <p key={index} className="whitespace-pre-line wrap-anywhere">{answer.body} <span className="text-slate">({formatDateTime(answer.created_at, lang)})</span></p>
                        ))}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm">{a.requestsNone}</p>
            )}
            <DataRequestForm t={text} kinds={t.labels.dataRequestKind} />
            <PageLink href={`/${lang}/delete-account`} className={LINK}>{t.leaving.accountLink}</PageLink>
          </section>
        </>
      ) : null}

      {menu ? <SignOutButton label={t.auth.signOut} home={`/${lang}`} /> : null}
    </div>
  );
}
