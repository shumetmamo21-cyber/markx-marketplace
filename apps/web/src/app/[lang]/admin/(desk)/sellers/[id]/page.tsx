import { notFound } from "next/navigation";

import { EarlierShops } from "@/components/admin/EarlierShops";
import { PaperCheck } from "@/components/admin/PaperCheck";
import { SellerDecision, SellerStanding } from "@/components/admin/StaffActions";
import { Icon } from "@/components/Icon";
import { Note } from "@/components/Note";
import { ShopTownForm } from "@/components/admin/PlaceForms";
import { ShopDelivery, whereItStands } from "@/components/ShopDelivery";
import { PageLink } from "@/components/PageLink";
import { Mark } from "@/components/StatusBadge";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { addisDay, formatDate, formatDateTime, formatPrice } from "@/lib/format";
import { fill, isLocale, type Messages } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { closedAs, codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { staffRules } from "@/lib/rules";
import { PAPERS } from "@/lib/shops";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";
import { finderWords } from "@/lib/place-words";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/sellers/[id]">) => staffTitled(params, (t) => t.admin.navSellers);

// One application: legal details, documents opened through five-minute
// links (each access logged by the API), and the decision (AD-01). Made for a phone in the
// shop itself (D-156): each photo opens on this page beside what the shop wrote.
export default async function SellerReviewPage({ params }: PageProps<"/[lang]/admin/sellers/[id]">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const seller = allowed(await api.GET("/api/v1/admin/sellers/{seller_id}", { params: { path: { seller_id: id } } }));
  if (!seller) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const a = staffRules(t.admin, (await api.GET("/api/v1/help", {})).data);
  const text = { admin: a, apiErrors: t.apiErrors };
  const { legal } = seller;
  /** What the shop wrote, beside the paper that must say the same. */
  const facts = (type: string) =>
    ([
      [t.seller.legalName, legal.legal_name],
      [t.seller.tradeName, legal.trade_name],
      ...(type === "shop_photo" ? [[t.seller.shopAddress, legal.shop_address]] : [[t.seller.tin, legal.tin], [t.seller.licence, legal.licence_number]]),
    ] as [string, string | null][]).filter((row): row is [string, string] => Boolean(row[1]));
  // In the order in which the shop is asked for them.
  const order = [...PAPERS.business, "other"] as string[];
  const papers = seller.documents.toSorted((one, other) => order.indexOf(one.doc_type) - order.indexOf(other.doc_type));
  const left = seller.documents.filter((one) => one.review_status === "pending").length;
  const wrong = seller.documents.filter((one) => one.review_status === "rejected" && one.review_note).map((one) => `${codeLabel(t, "docType", one.doc_type)}: ${one.review_note}`).join(" · ").slice(0, 1000);
  return (
    <div className="space-y-5">
      <header className="space-y-1">
        <p><PageLink href={`/${lang}/admin/sellers`} className={LINK}><Icon d={BACK} className="h-4 w-4" />{a.navSellers}</PageLink></p>
        <h1 className="text-2xl font-extrabold wrap-anywhere">{seller.legal.trade_name}</h1>
        <p className="text-slate">{seller.status === "closed" ? closedAs(t, seller.review_state) : `${codeLabel(t, "sellerStatus", seller.status)} · ${codeLabel(t, "reviewState", seller.review_state)}`}{seller.submitted_at ? ` · ${fill(a.submitted, { time: formatDateTime(seller.submitted_at, lang) })}` : ""}</p>
      </header>
      <section className={`${CARD} space-y-1 p-4 text-sm wrap-anywhere`}>
        <h2 className={HEADING}>{a.legal}</h2>
        <p className="font-semibold">{seller.legal.legal_name}</p>
        {seller.legal.tin ? <p>{fill(a.tin, { tin: seller.legal.tin })}</p> : null}
        {seller.legal.licence_number ? <p>{fill(a.licence, { licence: seller.legal.licence_number })}</p> : null}
        <p>{fill(a.address, { address: seller.legal.shop_address })}</p>
        <p>{fill(a.standsIn, { town: whereItStands(seller.legal.town, lang, t) })}</p>
        <p>{fill(a.contact, { phone: seller.legal.contact_phone })}</p>
      </section>
      <EarlierShops shops={seller.earlier_shops} lang={lang} t={t} />
      <section aria-labelledby="papers" className="space-y-3">
        <div>
          <h2 id="papers" className={HEADING}>{a.documents}</h2>
          <p className="text-sm text-slate">{a.viewDocument}</p>
          {seller.status === "applied" ? <p className="font-semibold">{left ? fill(a.papersLeft, { count: left }) : a.papersAllSeen}</p> : null}
        </div>
        <ul className="grid gap-3 lg:grid-cols-2">
          {papers.map((document) => (
            <li key={document.id}>
              <section className={`${CARD} h-full space-y-3 p-4`} data-paper={document.doc_type}>
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-extrabold">{codeLabel(t, "docType", document.doc_type)}</h3>
                    {document.expires_on && document.expires_on < addisDay() ? <Mark tone="problem">{t.seller.docRunOut}</Mark> : null}
                    <Mark tone={document.review_status === "accepted" ? "good" : document.review_status === "rejected" ? "problem" : "waiting"}>{codeLabel(t, "documentStatus", document.review_status)}</Mark>
                  </div>
                  <p className="text-sm text-slate">{formatDateTime(document.created_at, lang)}{document.expires_on ? ` · ${fill(t.seller.docExpiresOn, { date: formatDate(document.expires_on, lang) })}` : ""}</p>
                  {document.review_note ? <p className="text-sm font-semibold wrap-anywhere">{document.review_note}</p> : null}
                </div>
                <PaperCheck sellerId={seller.id} documentId={document.id} name={codeLabel(t, "docType", document.doc_type)} status={document.review_status} facts={facts(document.doc_type)} t={{ admin: a, applying: t.applying, apiErrors: t.apiErrors }} />
              </section>
            </li>
          ))}
          <li className={`${CARD} space-y-2 p-4`} data-paper="payout_account">
            <h3 className="font-extrabold">{a.payoutTitle}</h3>
            {seller.payout_accounts.length === 0 ? <p>{a.payoutNone}</p> : null}
            {seller.payout_accounts.map((account) => (
              <p key={account.id} className="wrap-anywhere">
                <span className="block text-sm text-slate">{account.provider_name} · {codeLabel(t, "payoutKind", account.kind)} · {fill(t.seller.payoutEnding, { last4: account.account_last4 })}</span>
                <span className="font-semibold">{account.account_name}</span>
              </p>
            ))}
            <p className="text-sm text-slate">{t.seller.legalName}</p>
            <p className="font-semibold wrap-anywhere">{seller.legal.legal_name}</p>
          </li>
        </ul>
      </section>
      <section aria-labelledby="standing" className={`${CARD} space-y-3 p-4`}>
        <h2 id="standing" className={HEADING}>{a.standingTitle}</h2>
        <p className="text-sm">
          {fill(a.levelNow, { level: seller.verification_level })}
          {seller.verified_at ? ` · ${fill(a.verifiedAt, { time: formatDateTime(seller.verified_at, lang) })}` : ""}
          {seller.shop_visited_at ? ` · ${fill(seller.seen_how === "video_call" ? a.calledAt : a.visitedAt, { time: formatDateTime(seller.shop_visited_at, lang) })}` : ""}
          {seller.recheck_due_on ? ` · ${fill(a.recheckDue, { date: formatDate(seller.recheck_due_on, lang) })}` : ""}
        </p>
        <p className="text-sm">{seller.rules_version && seller.rules_accepted_at ? fill(t.rules.shopAccepted, { version: seller.rules_version, date: formatDateTime(seller.rules_accepted_at, lang) }) : t.rules.shopNotAccepted}</p>
        <div>
          <h3 className="text-sm font-semibold">{a.checksTitle}</h3>
          <ul className="grid gap-1 text-sm sm:grid-cols-2">
            {Object.entries(seller.checks).filter(([key, done]) => done || key !== "owner_phone_confirmed").map(([key, done]) => (
              <li key={key}>{key === "shop_visited" ? a.seenHow : (t.store[`check_${key}` as keyof Messages["store"]] ?? key)}: {done ? a.checkDone : a.checkNotDone}</li>
            ))}
          </ul>
        </div>
        <SellerStanding sellerId={seller.id} status={seller.status} approved={seller.review_state === "approved"} level={seller.verification_level} t={text} />
      </section>
      {seller.status === "applied" ? null : <section aria-labelledby="ended" className={`${CARD} space-y-1 p-4 text-sm`} data-ended="">
        <h2 id="ended" className={HEADING}>{a.endedTitle}</h2>
        <p>{fill(a.endedLead, { delivered: seller.ended.delivered })}</p>
        <ul className="list-disc pl-5">
          <li>{fill(a.endedAll, { count: seller.ended.all_back })}</li>
          <li>{fill(a.endedPart, { count: seller.ended.part_back })}</li>
          <li>{fill(a.endedPiece, { count: seller.ended.another_piece })}</li>
        </ul>
        <p className="price font-semibold">{fill(a.endedBack, { amount: formatPrice(seller.ended.given_back_santim, lang) })}</p>
        <p><PageLink href={`/${lang}/admin/problems?shop=${seller.id}`} className={LINK}>{a.toCallProblems}</PageLink></p>
      </section>}
      <section aria-labelledby="sends" className={`${CARD} space-y-3 p-4 text-sm`}>
        <h2 id="sends" className={HEADING}>{t.sends.title}</h2>
        <ShopDelivery said={seller.delivery} lang={lang} t={t} />
        {seller.status === "closed" ? null : (
          <details>
            <summary className="min-h-12 cursor-pointer py-3 font-semibold text-highland underline">{t.places.shopTown}</summary>
            <ShopTownForm sellerId={seller.id} lang={lang} t={{ ...text, places: t.places, town: finderWords(t.town) }} />
          </details>
        )}
      </section>
      {seller.status === "applied" ? (
        <Note as="section" tone="ask">
          <SellerDecision sellerId={seller.id} wrong={wrong} t={text} />
        </Note>
      ) : null}
    </div>
  );
}
