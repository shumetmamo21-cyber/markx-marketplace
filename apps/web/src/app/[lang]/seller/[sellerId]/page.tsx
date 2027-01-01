import { notFound } from "next/navigation";

import { Icon } from "@/components/Icon";
import { FoldTitle } from "@/components/Fold";
import { NoNews } from "@/components/NoNews";
import { PhoneLate } from "@/components/phone/PhoneLate";
import { PhoneAsk } from "@/components/phone/PhoneAsk";
import { Note } from "@/components/Note";
import { NotLoaded } from "@/components/NotLoaded";
import { OwedBills } from "@/components/OwedBills";
import { PageLink } from "@/components/PageLink";
import { BackButton } from "@/components/seller/AwayForms";
import { FirstSteps } from "@/components/seller/FirstSteps";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { PricesBox } from "@/components/seller/PricesBox";
import { ApplicationBoxes } from "@/components/seller/ApplicationBoxes";
import { OwnPaper } from "@/components/seller/OwnPaper";
import { CloseShopForm } from "@/components/seller/ApplicationForms";
import { Mark } from "@/components/StatusBadge";
import { ProblemsLine, QuestionsLine, QuickActions, SellerSummary } from "@/components/seller/SellerSummary";
import { whereItStands } from "@/components/ShopDelivery";
import { WhereToPay } from "@/components/seller/WhereToPay";
import { accountHref } from "@/lib/account-parts";
import { allowed, found, tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { askWords } from "@/lib/ask-again";
import { addisDay, formatDate, formatDateTime, formatDay, formatDayName } from "@/lib/format";
import { fill, isLocale, type Messages } from "@/lib/i18n";
import { CHECK, NEXT } from "@/lib/icons";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { SHOP_ERRORS, withErrors } from "@/lib/page-errors";
import { pricesText } from "@/lib/notifications";
import { getMe } from "@/lib/session";
import { placeName } from "@/lib/my-place";
import { boxesSellerWords, closeSellerWords } from "@/lib/shop-form-words";
import { mayChangeApplication, newestPaper, PAPERS } from "@/lib/shops";
import { telegramStatus } from "@/lib/telegram";
import { titled } from "@/lib/title";
import { BUTTON, CARD, HEADING, LINK } from "@/lib/ui";

import { sellerMenu } from "./menu";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]">) => titled(params, (t) => t.seller.title);

// The seller centre (blueprint I.4, D.3; D-124). A shop that trades reads its
// summary first: a buyer's problem that waits for its answer, new orders,
// orders to prepare, this month's sales, fees and bills; then the quick
// actions. One still applying reads what is missing first (the API's list,
// for the owner). Below them: the offers' counts, every screen this member's
// role opens, and what MarkX checked.
export default async function SellerOverview({ params }: PageProps<"/[lang]/seller/[sellerId]">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = withErrors(await getMessages(lang), SHOP_ERRORS);
  const api = await serverApi();
  const path = { params: { path: { seller_id: sellerId } } };
  const me = await getMe();
  const membership = me?.sellers.find((m) => m.seller_id === sellerId);
  const waits = membership?.status === "active" ? "handle_orders" : membership?.status === "applied" ? "change_legal_details" : "";
  const waitsForNews = Boolean(membership?.capabilities.includes(waits));
  const [seller, dashboard, summary, telegram, news, steps, sends] = await Promise.all([
    api.GET("/api/v1/seller/{seller_id}", path),
    tried(api.GET("/api/v1/seller/{seller_id}/dashboard", path)),
    tried(api.GET("/api/v1/seller/{seller_id}/summary", path)),
    // The signed-in person's own connection, never a colleague's (D-093).
    tried(api.GET("/api/v1/me/telegram", {})),
    // Only whoever may answer orders waits for news of them (D-166), and who applied for MarkX's answer (D-207).
    waitsForNews ? tried(api.GET("/api/v1/me/news", {})) : null,
    // Only for whoever may do them (D-147); nothing for a shop that has done them all.
    membership?.status === "active" && membership.capabilities.includes("edit_store") ? tried(api.GET("/api/v1/seller/{seller_id}/first-steps", path)) : null,
    // Whoever can change where the shop sends reads that a price of it is too high (D-180).
    membership?.status === "active" && membership.capabilities.includes("edit_store") ? tried(api.GET("/api/v1/seller/{seller_id}/delivery", path)) : null,
  ]);
  const s = t.seller;
  const shop = allowed(seller);
  if (!shop) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const base = `/${lang}/seller/${sellerId}`;
  const screens = membership ? sellerMenu(lang, sellerId, membership, t).filter((item) => item.href !== base) : [];
  const checks = Object.entries(shop.checks).filter(([, done]) => done).map(([key]) => key);
  const d = dashboard.data;
  const active = shop.status === "active";
  const applying = shop.status === "applied";
  const suspended = shop.status === "suspended";
  // The owner's own application, which can still be sent to MarkX.
  const sending = applying && mayChangeApplication(shop.review_state) && shop.capabilities.includes("change_legal_details");
  const owed = sending ? await tried(api.GET("/api/v1/seller/owed", {})) : null;
  // What the boxes of the application show: read here, or the page says that it could not be.
  const [papers, accounts, legal] = sending
    ? await Promise.all([
        api.GET("/api/v1/seller/{seller_id}/documents", path).then(found),
        api.GET("/api/v1/seller/{seller_id}/payout-accounts", path).then(found),
        api.GET("/api/v1/seller/{seller_id}/legal", path).then(found),
      ])
    : [[], [], null];
  const others = papers.filter((one) => one.doc_type === "other");
  // How MarkX's answer comes, as this person's news comes now and not as it might (D-207).
  const comes = { telegram: t.applying.nextTelegram, email: t.applying.nextEmail, phone: t.applying.nextPhone, none: null }[news?.data?.by ?? "none"];
  const canConnect = telegram.data && telegram.data.available !== false && telegramStatus(telegram.data) !== "connected";
  const standing = fill(s.homeStatus, { status: codeLabel(t, "sellerStatus", shop.status), review: codeLabel(t, "reviewState", shop.review_state) });
  const levelAndRole = `${fill(s.homeLevel, { level: shop.verification_level })} · ${fill(s.homeRole, { role: codeLabel(t, "sellerRole", shop.role) })}`;
  const paused = summary.data?.orders_paused_since;
  return (
    <div className="space-y-4">
      {active ? (
        // A shop that trades has read this before: one line, and then its work.
        <header className="flex flex-wrap items-baseline justify-between gap-x-4">
          <h1 className="text-2xl font-extrabold wrap-anywhere">{shop.store.name}</h1>
          <p className="text-sm text-slate">{standing}</p>
        </header>
      ) : (
        <header className="space-y-1">
          <h1 className="text-2xl font-extrabold">{shop.store.name}</h1>
          <p className="text-sm">{standing}</p>
          <p className="text-sm text-slate">{levelAndRole}</p>
          {applying && shop.submitted_at ? <p className="text-sm text-slate">{fill(s.submittedOn, { date: formatDateTime(shop.submitted_at, lang) })}</p> : null}
        </header>
      )}

      {/* Away: buyers cannot order, so it stands above the work (D-171). */}
      {active && summary.data?.opening?.state === "away" ? (
        <Note tone="problem" strong as="section" aria-labelledby="away" className="space-y-3">
          <h2 id="away" className={HEADING}>{t.hours.awayTitle}</h2>
          <p>{summary.data.away_by === "markx" || !summary.data.opening.back_on ? t.hours.awayByMarkxNow : fill(t.hours.awayNow, { day: formatDayName(summary.data.opening.back_on, lang) })}</p>
          {shop.capabilities.includes("edit_store") ? <BackButton sellerId={sellerId} t={{ hours: t.hours, apiErrors: t.apiErrors }} /> : null}
        </Note>
      ) : null}

      {/* Before the application is sent nobody waits for an answer, and Telegram is asked when it is. */}
      <NoNews news={applying && shop.review_state === "draft" ? undefined : news?.data} who={applying ? "applicant" : "shop"} lang={lang} t={t} />

      {shop.review_note ? <Note tone="problem">{fill(s.reviewNote, { note: shop.review_note })}</Note> : null}

      {steps?.data?.length ? (
        <FirstSteps
          sellerId={sellerId}
          steps={steps.data}
          links={{ product: `${base}/listings/new`, shop: `${base}/store`, hours: `${base}/hours`, delivery: `${base}/delivery`, telegram: news?.data?.bot_link ?? `${accountHref(lang, "security")}#telegram`, sign: `${base}/store#share-store` }}
          t={{ firstSteps: t.firstSteps, apiErrors: t.apiErrors }}
        />
      ) : null}

      {/* A shop that has not said where it sends (D-182): nothing of it is brought to anybody yet. */}
      {active && sends?.data && (sends.data.markx_gone || (!sends.data.said && sends.data.own_town === "none")) ? (
        <Note tone="problem" as="section" aria-labelledby="nothing-sent" className="space-y-2">
          <h2 id="nothing-sent" className={HEADING}>{sends.data.other_towns === "none" ? t.sending.nothingTitle : t.sending.sayWhere}</h2>
          <p>{fill(sends.data.markx_gone ? t.sending.markxGone : t.sending.nothing, { town: placeName({ en: sends.data.town_name_en, am: sends.data.town_name_am }, lang) })}</p>
          <PageLink href={`${base}/delivery`} className={LINK}>{t.sending.sayWhere}</PageLink>
        </Note>
      ) : null}
      {/* The one question about what is for pick-up only: it is answered on the page "Delivery". */}
      {active && sends?.data?.pick_up_only ? (
        <Note tone="ask" as="section" aria-labelledby="send-too" className="space-y-1">
          <h2 id="send-too" className={HEADING}>{sends.data.pick_up_only === 1 ? t.sending.askTitleOne : fill(t.sending.askTitle, { count: sends.data.pick_up_only })}</h2>
          <PageLink href={`${base}/delivery#send-too`} className={LINK}>{t.sending.askGo}</PageLink>
        </Note>
      ) : null}

      {/* Staff set the highest price of a delivery lower than one of the shop's (D-180). */}
      {active && sends?.data?.too_dear ? (
        <Note tone="problem" as="section" aria-labelledby="too-dear" className="space-y-2">
          <h2 id="too-dear" className={HEADING}>{t.sending.tooDearTitle}</h2>
          <p>{t.sending.tooDear}</p>
          <PageLink href={`${base}/delivery`} className={LINK}>{t.sending.changePrice}</PageLink>
        </Note>
      ) : null}

      {active && shop.capabilities.includes("change_payout_account") ? <WhereToPay said={sends?.data} base={base} t={t} /> : null}

      {/* Before products disappear, and while they are hidden: the words of the message, and its button (D-139). */}
      {active && shop.capabilities.includes("manage_offers") ? (
        <PricesBox sellerId={sellerId} words={summary.data?.prices ? pricesText(t, lang, summary.data.prices) : null} hidden={Boolean(summary.data?.prices?.hidden)} title={s.pricesTitle} label={s.checkIn} doneText={s.checkedIn} t={{ apiErrors: t.apiErrors }}>
          <PageLink href={`${base}/offers`} className={LINK}>{s.pricesChanged}</PageLink>
        </PricesBox>
      ) : null}

      {/* The API checks once more that nothing is missing (application_incomplete). */}
      {owed && !owed.data ? <NotLoaded t={t} /> : null}
      {owed?.data?.bills.length ? (
        // A bill came while the application was being written (D-131): which
        // one, and how to pay it, in place of a button that would be refused.
        <Note tone="ask" as="section" aria-labelledby="owes" className="space-y-3">
          <h2 id="owes" className={HEADING}>{s.owesTitle}</h2>
          <p>{s.owesFirst}</p>
          <OwedBills owed={owed.data} lang={lang} t={t} />
        </Note>
      ) : null}
      {sending ? (
        // Everything the application needs, each in its own box (D-156).
        <section aria-labelledby="missing" className="space-y-4">
          <div>
            <h2 id="missing" className={HEADING}>{s.missingTitle}</h2>
            <p className="text-slate">{t.applying.lead}</p>
          </div>
          <ApplicationBoxes
            lang={lang}
            sellerId={sellerId}
            papers={[...PAPERS[shop.kind === "individual" ? "individual" : "business"], ...(others.length || shop.review_state === "needs_documents" ? (["other"] as const) : [])].map((type) => ({ type, sent: type === "other" ? (others.at(-1) ?? null) : newestPaper(papers, type) }))}
            missing={shop.missing}
            account={accounts.find((one) => one.status === "active") ?? accounts[0] ?? null}
            proof={me?.step_proof_needed ?? "none"}
            signIn={`/${lang}/sign-in?next=${encodeURIComponent(base)}`}
            owes={Boolean(owed?.data?.bills.length)}
            t={{ applying: t.applying, seller: boxesSellerWords(t), apiErrors: t.apiErrors, moneyProof: t.moneyProof, labels: { docType: t.labels.docType, payoutKind: t.labels.payoutKind } }}
          />
          {others.length > 1 ? (
            // Every other paper but the last one, which stands in its box.
            <ul className="grid gap-3 lg:grid-cols-2">
              {others.slice(0, -1).map((one) => (
                <li key={one.id} className={`${CARD} space-y-2 p-4`}>
                  <p className="flex flex-wrap items-center justify-between gap-2"><span className="font-semibold">{t.labels.docType.other} · {formatDateTime(one.created_at, lang)}</span><Mark>{codeLabel(t, "documentStatus", one.review_status)}</Mark></p>
                  {one.review_note ? <p className="text-sm wrap-anywhere">{fill(s.reviewNote, { note: one.review_note })}</p> : null}
                  <OwnPaper sellerId={sellerId} documentId={one.id} name={t.labels.docType.other} open={t.applying.show} t={{ applying: t.applying, apiErrors: t.apiErrors }} />
                </li>
              ))}
            </ul>
          ) : null}
          {legal ? (
            <div className={`${CARD} space-y-1 p-4 text-sm wrap-anywhere`}>
              <h3 className="font-extrabold">{t.applying.typedTitle}</h3>
              <p>{legal.legal_name} · {legal.trade_name}</p>
              <p>{[legal.tin && `TIN ${legal.tin}`, legal.licence_number, legal.contact_phone].filter(Boolean).join(" · ")}</p>
              <p>{[legal.shop_address, legal.town && whereItStands(legal.town, lang, t)].filter(Boolean).join(" · ")}</p>
              <PageLink href={`${base}/legal`} className={LINK}>{t.applying.typedChange}</PageLink>
            </div>
          ) : null}
        </section>
      ) : null}
      {applying && shop.review_state === "pending" ? (
        <Note as="section" tone="good" aria-labelledby="next" className="space-y-2">
          <h2 id="next" className={HEADING}>{t.applying.nextTitle}</h2>
          <p>{t.applying.next1}</p>
          <p>{t.applying.next2}</p>
          {comes ? <p className="font-semibold">{comes}</p> : null}
          {canConnect ? (
            <>
              <p className="font-semibold">{t.applying.nextConnect}</p>
              <PageLink href={`${accountHref(lang, "security")}#telegram`} className={BUTTON}>{s.telegramManage}</PageLink>
            </>
          ) : comes ? null : <p className="font-semibold">{t.applying.nextMessages}</p>}
        </Note>
      ) : null}

      {suspended ? (
        <Note tone="problem" role="alert" className="flex flex-wrap items-center justify-between gap-x-3 font-semibold">
          <p>{t.notifications.seller_suspended}</p>
          <PageLink href={`/${lang}/help#help-contact`} className={LINK}>{t.menu.help}</PageLink>
        </Note>
      ) : null}
      {/* To everyone who waits for orders; the bill itself only to those who may see it. */}
      {paused ? <Note tone="problem" role="alert" className="font-semibold">{fill(shop.capabilities.includes("see_statements") ? s.ordersPaused : s.ordersPausedMember, { date: formatDay(paused, lang) })}</Note> : null}

      {/* A shop that may not sell yet has no orders and no sales to sum up, and nothing to add. */}
      {applying ? null : (
        <>
          <ProblemsLine orders={summary.data?.orders} base={base} t={t} />
          <QuestionsLine waiting={summary.data?.questions_waiting} base={base} t={t} />
          {summary.data ? <SellerSummary summary={summary.data} base={base} lang={lang} t={t} /> : <NotLoaded t={t} />}
          {/* After its numbers. The home screen is offered once the shop was approved, and not before (D-203). */}
          {news?.data?.phone_offered ? <PhoneLate who="shop" home={active} lang={lang}><PhoneAsk who="shop" by={news.data.by} t={t} /></PhoneLate> : null}
          <QuickActions can={(capability) => shop.capabilities.includes(capability)} active={active} base={base} t={t} />
        </>
      )}

      <section aria-labelledby="stock" className={`${CARD} space-y-1 p-4`}>
        <h2 id="stock" className={HEADING}>
          {shop.capabilities.includes("manage_offers") ? (
            <PageLink href={`${base}/offers`} className="flex min-h-12 items-center justify-between gap-2 hover:underline">
              {s.stockTitle}
              <Icon d={NEXT} className="h-4 w-4 text-slate" />
            </PageLink>
          ) : s.stockTitle}
        </h2>
        {!active ? <p className="text-slate">{applying ? s.addWhenActive : s.offersHidden}</p> : d ? <p className="text-slate">{fill(s.counts, { active: d.active_offers, paused: d.paused_offers, stale: d.prices_to_confirm, low: d.low_stock_offers })}</p> : <NotLoaded t={t} />}
      </section>

      {/* On a wide screen they stand beside the page already. */}
      <nav aria-labelledby="screens" className="space-y-2 md:hidden">
        <h2 id="screens" className={HEADING}>{s.screensTitle}</h2>
        <div className="@container">
          <ul className="grid grid-cols-2 gap-2 @min-[19rem]:grid-cols-3 @lg:grid-cols-4 @2xl:grid-cols-5">
            {screens.map((item) => (
              <li key={item.href} className="min-w-0">
                <PageLink href={item.href} className={`${CARD} flex h-full min-h-20 flex-col items-center gap-1 px-1 py-3 text-center text-sm font-semibold hover:border-highland`}>
                  <Icon d={item.icon} className="h-6 w-6 text-highland" />
                  <span className="max-w-full wrap-anywhere">{item.label}</span>
                </PageLink>
              </li>
            ))}
          </ul>
        </div>
      </nav>

      {/* The guide for whoever sells online for the first time (D-142). */}
      <PageLink href={`/${lang}/selling`} className={`${CARD} flex min-h-12 items-center justify-between gap-2 p-4 font-semibold hover:underline`}>
        <span className="min-w-0 wrap-anywhere">{t.guide.title}</span>
        <Icon d={NEXT} className="h-4 w-4 text-slate" />
      </PageLink>

      {/* Where this server has no Telegram there is nothing to set up, and nothing is said of it (D-200). */}
      {telegram.data?.available === false ? null : <section aria-labelledby="telegram-alerts" className={`${CARD} space-y-1 p-4`}>
        <h2 id="telegram-alerts" className={HEADING}>{s.telegramTitle}</h2>
        {telegram.data ? <p>{fill(s.telegramState, { status: t.account.telegram.status[telegramStatus(telegram.data)] })}</p> : <NotLoaded t={t} />}
        <PageLink href={`${accountHref(lang, "security")}#telegram`} className={LINK}>{s.telegramManage}</PageLink>
      </section>}

      {active || checks.length || shop.recheck_due_on ? (
        <section aria-labelledby="checked" className={`${CARD} space-y-2 p-4`}>
          <h2 id="checked" className={HEADING}>{s.checksTitle}</h2>
          {active ? <p className="text-sm text-slate">{levelAndRole}</p> : null}
          {checks.length ? (
            <ul className="grid gap-1 sm:grid-cols-2">
              {checks.map((key) => (
                <li key={key} className="flex items-start gap-2"><Icon d={CHECK} className="mt-0.5 h-5 w-5 text-highland" /><span className="min-w-0 wrap-anywhere">{t.store[`check_${key}` as keyof Messages["store"]] ?? key}</span></li>
              ))}
            </ul>
          ) : null}
          {/* A day that is over is nothing to wait for (D-195). */}
          {shop.recheck_due_on ? <p className="text-sm text-slate">{shop.recheck_due_on < addisDay() ? s.recheckNow : fill(s.recheckDue, { date: formatDate(shop.recheck_due_on, lang) })}</p> : null}
        </section>
      ) : null}

      {shop.capabilities.includes("transfer_or_close") && shop.status !== "closed" ? (
        <details id="close" className="scroll-mt-24 rounded-card border border-clay bg-white px-4 py-2">
          <FoldTitle className="text-clay">{s.closeTitle}</FoldTitle>
          <CloseShopForm lang={lang} sellerId={sellerId} shop={shop.store.name} words={askWords(t, "close")} signIn={`/${lang}/sign-in?next=${encodeURIComponent(`/${lang}/seller/${sellerId}#close`)}`} t={{ seller: closeSellerWords(t), apiErrors: t.apiErrors }} />
        </details>
      ) : null}
    </div>
  );
}
