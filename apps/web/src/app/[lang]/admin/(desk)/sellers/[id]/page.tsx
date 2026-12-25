import { notFound } from "next/navigation";

import { EarlierShops } from "@/components/admin/EarlierShops";
import { DocumentReview, SellerDecision, SellerStanding } from "@/components/admin/StaffActions";
import { Icon } from "@/components/Icon";
import { Note } from "@/components/Note";
import { PageLink } from "@/components/PageLink";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDate, formatDateTime } from "@/lib/format";
import { fill, isLocale, type Messages } from "@/lib/i18n";
import { BACK } from "@/lib/icons";
import { closedAs, codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { staffRules } from "@/lib/rules";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/sellers/[id]">) => staffTitled(params, (t) => t.admin.navSellers);

// One application: legal details, documents opened through five-minute
// links (each access logged by the API), and the decision (AD-01).
export default async function SellerReviewPage({ params }: PageProps<"/[lang]/admin/sellers/[id]">) {
  const { lang, id } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const seller = allowed(await api.GET("/api/v1/admin/sellers/{seller_id}", { params: { path: { seller_id: id } } }));
  if (!seller) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const a = staffRules(t.admin, (await api.GET("/api/v1/help", {})).data);
  const text = { admin: a, apiErrors: t.apiErrors };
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
        <p>{fill(a.contact, { phone: seller.legal.contact_phone })}</p>
      </section>
      <EarlierShops shops={seller.earlier_shops} lang={lang} t={t} />
      <section className="space-y-3">
        <h2 className={HEADING}>{a.documents}</h2>
        <ul className="grid gap-3 md:grid-cols-2">
          {seller.documents.map((document) => (
            <li key={document.id} className={`${CARD} space-y-2 p-4`}>
              <p className="font-semibold">{codeLabel(t, "docType", document.doc_type)}</p>
              <p className="text-sm text-slate">{fill(a.docStatus, { status: codeLabel(t, "documentStatus", document.review_status) })}{document.review_note ? ` · ${document.review_note}` : ""}</p>
              <DocumentReview sellerId={seller.id} documentId={document.id} t={text} />
            </li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="standing" className={`${CARD} space-y-3 p-4`}>
        <h2 id="standing" className={HEADING}>{a.standingTitle}</h2>
        <p className="text-sm">
          {fill(a.levelNow, { level: seller.verification_level })}
          {seller.verified_at ? ` · ${fill(a.verifiedAt, { time: formatDateTime(seller.verified_at, lang) })}` : ""}
          {seller.shop_visited_at ? ` · ${fill(a.visitedAt, { time: formatDateTime(seller.shop_visited_at, lang) })}` : ""}
          {seller.recheck_due_on ? ` · ${fill(a.recheckDue, { date: formatDate(seller.recheck_due_on, lang) })}` : ""}
        </p>
        <p className="text-sm">{seller.rules_version && seller.rules_accepted_at ? fill(t.rules.shopAccepted, { version: seller.rules_version, date: formatDateTime(seller.rules_accepted_at, lang) }) : t.rules.shopNotAccepted}</p>
        <div>
          <h3 className="text-sm font-semibold">{a.checksTitle}</h3>
          <ul className="grid gap-1 text-sm sm:grid-cols-2">
            {Object.entries(seller.checks).map(([key, done]) => (
              <li key={key}>{t.store[`check_${key}` as keyof Messages["store"]] ?? key}: {done ? a.checkDone : a.checkNotDone}</li>
            ))}
          </ul>
        </div>
        <SellerStanding sellerId={seller.id} status={seller.status} approved={seller.review_state === "approved"} level={seller.verification_level} t={text} />
      </section>
      {seller.status === "applied" ? (
        <Note as="section" tone="ask">
          <SellerDecision sellerId={seller.id} t={text} />
        </Note>
      ) : null}
    </div>
  );
}
