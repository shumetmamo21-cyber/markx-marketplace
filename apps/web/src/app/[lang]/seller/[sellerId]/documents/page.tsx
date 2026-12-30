import { notFound, redirect } from "next/navigation";

import { NotAllowed } from "@/components/seller/NotAllowed";
import { OwnPaper } from "@/components/seller/OwnPaper";
import { DocumentUploadForm } from "@/components/seller/SellerForms";
import { Mark } from "@/components/StatusBadge";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { addisDay, formatDate, formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";
import { mayChangeApplication } from "@/lib/shops";
import { shopTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/documents">) => shopTitled(params, (t) => t.seller.documentsTitle);

// The owner's documents (blueprint D.3, C.3): what was sent, what MarkX
// decided and why, and an upload. Files open only behind a link the API signs
// for this person (D-062's pattern); where they are kept is F-01, undecided.
export default async function SellerDocumentsPage({ params }: PageProps<"/[lang]/seller/[sellerId]/documents">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const documents = allowed(await api.GET("/api/v1/seller/{seller_id}/documents", { params: { path: { seller_id: sellerId } } }));
  if (!documents) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  // While the shop applies, each paper has its box on the page of the application (D-156).
  const shop = (await getMe())?.sellers.find((mine) => mine.seller_id === sellerId);
  if (shop?.status === "applied" && mayChangeApplication(shop.review_state)) redirect(`/${lang}/seller/${sellerId}#missing`);
  const s = t.seller;
  const { saved, docUpload, docUploaded, docType, docFile, docExpires } = s;
  const text = { seller: { saved, docUpload, docUploaded, docType, docFile, docExpires }, apiErrors: t.apiErrors };
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.documentsTitle}</h1>
      <p className="text-slate">{s.documentsLead}</p>
      {documents.length === 0 ? <p>{s.docNone}</p> : null}
      <ul className="space-y-2">
        {documents.map((document) => (
          <li key={document.id} className={`${CARD} space-y-2 p-4`}>
            <p className="flex flex-wrap items-center justify-between gap-2">
              <span>
                <span className="block font-semibold">{codeLabel(t, "docType", document.doc_type)}</span>
                <span className="block text-sm text-slate">{formatDateTime(document.created_at, lang)}{document.expires_on ? ` · ${fill(s.docExpiresOn, { date: formatDate(document.expires_on, lang) })}` : ""}</span>
              </span>
              {/* An accepted paper whose day is over is not good any more (D-195). */}
              {document.review_status === "accepted" && document.expires_on && document.expires_on < addisDay() ? <Mark tone="waiting">{s.docRunOut}</Mark> : <Mark>{codeLabel(t, "documentStatus", document.review_status)}</Mark>}
            </p>
            {document.review_note ? <p className="text-sm">{fill(s.reviewNote, { note: document.review_note })}</p> : null}
            <OwnPaper sellerId={sellerId} documentId={document.id} name={codeLabel(t, "docType", document.doc_type)} open={t.applying.show} t={{ applying: t.applying, apiErrors: t.apiErrors }} />
          </li>
        ))}
      </ul>
      <section className={`${CARD} p-4`}>
        <DocumentUploadForm sellerId={sellerId} t={text} types={t.labels.docType} />
      </section>
    </div>
  );
}
