import { browserApi, errorCode } from "./api/browser";

/** Where a paper of a shop can be seen for the next five minutes, or why not. */
export type PaperLink = Promise<{ url: string } | { code: string }>;

/** One of the shop's own papers, for this member alone. */
export async function ownPaper(sellerId: string, documentId: string): PaperLink {
  const { data, error } = await browserApi.POST("/api/v1/seller/{seller_id}/documents/{document_id}/link", { params: { path: { seller_id: sellerId, document_id: documentId } } });
  return data ? { url: data.url } : { code: errorCode(error) };
}

/** The same for MarkX's staff who check shops. */
export async function paperForStaff(sellerId: string, documentId: string): PaperLink {
  const { data, error } = await browserApi.POST("/api/v1/admin/sellers/{seller_id}/documents/{document_id}/link", { params: { path: { seller_id: sellerId, document_id: documentId } } });
  return data ? { url: data.url } : { code: errorCode(error) };
}
