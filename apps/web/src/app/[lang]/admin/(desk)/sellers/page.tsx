import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { Mark } from "@/components/StatusBadge";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { NEXT } from "@/lib/icons";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { staffTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/sellers">) => staffTitled(params, (t) => t.admin.navSellers);

// Applications waiting for review (AD-01), oldest first as the API sends them.
export default async function SellerQueuePage({ params }: PageProps<"/[lang]/admin/sellers">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const [pending, missing] = await Promise.all([
    api.GET("/api/v1/admin/sellers", { params: { query: { review_state: "pending" } } }),
    api.GET("/api/v1/admin/sellers", { params: { query: { review_state: "needs_documents" } } }),
  ]);
  const [sent, asked] = [allowed(pending), allowed(missing)];
  if (!sent || !asked) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const rows = [...sent, ...asked];
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{t.admin.sellersTitle}</h1>
      {rows.length === 0 ? <EmptyState title={t.admin.noSellers} /> : null}
      <ul className="space-y-3">
        {rows.map((row) => (
          <li key={row.id}>
            <PageLink href={`/${lang}/admin/sellers/${row.id}`} className={`${CARD} group flex items-center gap-3 p-4 hover:border-highland`}>
              <span className="min-w-0 flex-1 space-y-1">
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="min-w-0 font-bold wrap-anywhere group-hover:underline">{row.trade_name}</span>
                  {/* What waits for MarkX is the louder one. */}
                  <Mark tone={row.review_state === "pending" ? "waiting" : "plain"}>{codeLabel(t, "reviewState", row.review_state)}</Mark>
                </span>
                <span className="block text-sm text-slate wrap-anywhere">{row.legal_name}</span>
                {row.submitted_at ? <span className="block text-sm text-slate">{fill(t.admin.submitted, { time: formatDateTime(row.submitted_at, lang) })}</span> : null}
              </span>
              <Icon d={NEXT} className="h-4 w-4 text-slate" />
            </PageLink>
          </li>
        ))}
      </ul>
    </div>
  );
}
