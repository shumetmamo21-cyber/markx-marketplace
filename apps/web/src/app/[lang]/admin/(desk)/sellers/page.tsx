import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { More } from "@/components/More";
import { Older } from "@/components/Older";
import { PageLink } from "@/components/PageLink";
import { Mark } from "@/components/StatusBadge";
import { Tabs } from "@/components/Tabs";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDate, formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { NEXT } from "@/lib/icons";
import { closedAs, codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { pageBefore } from "@/lib/orders-view";
import { staffTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/sellers">) => staffTitled(params, (t) => t.admin.navSellers);

const PAGE = 50;

// Applications waiting for review (AD-01), oldest first as the API sends them. Behind the
// second tab every shop that is closed, the newest first (D-155): one that its owner closed
// while its application waited does not wait any more, and stands there.
/** So many of each kind at first, and with each "more" (D-193). */
const STEP = 50;

export default async function SellerQueuePage({ params, searchParams }: PageProps<"/[lang]/admin/sellers">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const query = await searchParams;
  const closed = query.show === "closed";
  // Shops whose yearly check is due (D.3, AD-01; D-195).
  const check = query.show === "check";
  const after = closed ? pageBefore(query.after) : undefined;
  const many = askedMore(query.more, STEP);
  const t = await getMessages(lang);
  const api = await serverApi();
  const found = (await Promise.all(
    closed
      ? [api.GET("/api/v1/admin/sellers", { params: { query: { status: "closed", newest_first: true, limit: PAGE + 1, after } } })]
      : check
        ? [api.GET("/api/v1/admin/sellers", { params: { query: { recheck_due: true, limit: many + 1 } } })]
        : (["pending", "needs_documents"] as const).map((review_state) => api.GET("/api/v1/admin/sellers", { params: { query: { review_state, limit: many + 1 } } })),
  )).map(allowed);
  const a = t.admin;
  if (found.some((part) => !part)) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const all = found.flatMap((part) => part ?? []);
  const rows = closed ? all.slice(0, PAGE) : all;
  const here = `/${lang}/admin/sellers`;
  // What waits comes from two lists, each with its own end.
  const goesOn = !closed && found.some((part) => (part?.length ?? 0) > many);
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.sellersTitle}</h1>
      <Tabs
        label={a.sellersTitle}
        tabs={[
          { href: here, text: a.sellersWaiting, here: !closed && !check },
          { href: `${here}?show=check`, text: a.sellersToCheck, here: check },
          { href: `${here}?show=closed`, text: a.sellersClosed, here: closed },
        ]}
      />
      {rows.length === 0 ? <EmptyState title={closed ? a.noClosedSellers : check ? a.noSellersToCheck : a.noSellers} /> : null}
      <ul id="applications" className="space-y-3">
        {rows.map((row) => (
          <li key={row.id}>
            <PageLink href={`${here}/${row.id}`} className={`${CARD} group flex items-center gap-3 p-4 hover:border-highland`}>
              <span className="min-w-0 flex-1 space-y-1">
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="min-w-0 font-bold wrap-anywhere group-hover:underline">{row.trade_name}</span>
                  {/* What waits for MarkX is the louder one. */}
                  <Mark tone={!closed && row.review_state === "pending" ? "waiting" : "plain"}>{closed ? closedAs(t, row.review_state) : codeLabel(t, "reviewState", row.review_state)}</Mark>
                </span>
                <span className="block text-sm text-slate wrap-anywhere">{row.legal_name}</span>
                {check && row.recheck_due_on ? <span className="block text-sm text-slate">{fill(a.recheckDue, { date: formatDate(row.recheck_due_on, lang) })}</span> : row.submitted_at ? <span className="block text-sm text-slate">{fill(a.submitted, { time: formatDateTime(row.submitted_at, lang) })}</span> : null}
              </span>
              <Icon d={NEXT} className="h-4 w-4 text-slate" />
            </PageLink>
          </li>
        ))}
      </ul>
      <More path={here} query={{ show: check ? "check" : undefined }} list="applications" shown={rows.length} many={many} step={STEP} there={goesOn} t={t} />
      {closed ? (
        <Older
          list={a.sellersClosed}
          newest={after ? `${here}?show=closed` : null}
          older={all.length > PAGE ? `${here}?show=closed&after=${rows.at(-1)!.id}` : null}
          words={a.closedPages}
        />
      ) : null}
    </div>
  );
}
