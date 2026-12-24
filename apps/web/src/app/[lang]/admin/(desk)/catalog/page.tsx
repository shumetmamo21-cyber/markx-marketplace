import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { ProposalDecision } from "@/components/admin/StaffActions";
import { Older } from "@/components/Older";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale, type Locale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { pageBefore } from "@/lib/orders-view";
import { langOf } from "@/lib/words-lang";

const PAGE = 20;
const AT_ONCE = 200;

/** Every approved product of the shared catalogue, by name: what a proposal may be a
 * duplicate of. A shop's own listing never is (D-114). */
async function sharedProducts(api: Awaited<ReturnType<typeof serverApi>>, lang: Locale) {
  const all: { id: string; name: string }[] = [];
  for (let after: string | undefined; ; ) {
    const data = found(await api.GET("/api/v1/admin/catalog/products", { params: { query: { status: "approved", shared_only: true, limit: AT_ONCE, after, lang } } }));
    all.push(...data.map(({ id, name }) => ({ id, name })));
    if (data.length < AT_ONCE) return all.sort((one, other) => one.name.localeCompare(other.name, lang));
    after = data.at(-1)!.id;
  }
}

// Products sellers proposed, waiting for a catalogue curator (AD-02, D.5):
// approve, turn down with a note, or merge into the approved product it
// duplicates. Nothing is shown to buyers until a curator approves it, and
// then only with a photo (D-113): a seller's suggestion comes with at least
// one, which staff see on the product's page before deciding. The one that waits
// longest stands first, and none is left out: the others are on the next pages (D-150).
export default async function ProposalsPage({ params, searchParams }: PageProps<"/[lang]/admin/catalog">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const after = pageBefore((await searchParams).after);
  const t = await getMessages(lang);
  const api = await serverApi();
  const pending = await api.GET("/api/v1/admin/catalog/products", { params: { query: { status: "pending_review", oldest_first: true, limit: PAGE + 1, after, lang } } });
  const a = t.admin;
  if (pending.response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const text = { admin: a, apiErrors: t.apiErrors };
  const waiting = found(pending);
  const first = `/${lang}/admin/catalog`;
  // Those of this page were decided meanwhile.
  if (after && waiting.length === 0) redirect(first);
  const rows = waiting.slice(0, PAGE);
  const next = waiting.length > PAGE ? `${first}?after=${rows.at(-1)!.id}` : null;
  const survivors = rows.length ? await sharedProducts(api, lang) : [];
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.catalogTitle}</h1>
      {rows.length === 0 ? <p className="text-slate">{a.noProposals}</p> : null}
      <ul className="space-y-4">
        {rows.map((row) => (
          <li key={row.id} className="space-y-3 rounded-card border border-line bg-white p-4">
            <div>
              <p lang={langOf(row.name, lang)} className="font-bold">{row.name}</p>
              <p className="text-sm text-slate">
                {row.proposed_by_seller_id ? a.proposedBySeller : a.proposedByStaff} · {formatDateTime(row.created_at, lang)} · {row.slug}
              </p>
              <p><Link href={`/${lang}/admin/products/${row.id}`} className="inline-flex min-h-12 items-center font-semibold underline">{a.photosTitle} · {fill(a.photoCount, { count: row.photo_count })}</Link></p>
            </div>
            <ProposalDecision productId={row.id} approved={survivors} lang={lang} t={text} />
          </li>
        ))}
      </ul>
      <Older list={a.catalogTitle} newest={after ? first : null} older={next} words={{ newest: a.catalogFirst, older: a.catalogNext }} />
    </div>
  );
}
