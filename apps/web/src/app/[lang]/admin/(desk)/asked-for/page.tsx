import { notFound } from "next/navigation";

import { AnswerAsked, AskedNumber, ReleaseWish, WithdrawWish } from "@/components/admin/AskedForms";
import { EmptyState } from "@/components/EmptyState";
import { Note } from "@/components/Note";
import { PageLink } from "@/components/PageLink";
import { serverApi } from "@/lib/api/server";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { staffTitled } from "@/lib/title";
import { CARD, CHIP, CHIP_CHOSEN, HEADING, LINK } from "@/lib/ui";

type Asked = components["schemas"]["AskedOut"];

function Answer({ one, words, lang }: { one: Asked; words: string | null; lang: string }) {
  if (!words) return null;
  return (
    <div>
      <p className="font-semibold">{words}</p>
      {one.answer_note ? <p className="wrap-anywhere">{one.answer_note}</p> : null}
      {one.product_slug ? <PageLink href={`/${lang}/p/${one.product_slug}`} className={LINK}>{one.product_slug}</PageLink> : null}
    </div>
  );
}

const TABS = ["open", "to_call", "answered"] as const;

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/asked-for">) => staffTitled(params, (t) => t.admin.navAsked);

// What people asked for when a search found nothing (D-140): the same words
// together, what most people ask for first. No number stands on this page before it is
// opened, by the roles that may see how to reach a buyer, and that is written down.
export default async function AskedForPage({ params, searchParams }: PageProps<"/[lang]/admin/asked-for">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const wanted = (await searchParams).status;
  const status = TABS.find((one) => one === wanted) ?? "open";
  const { data, response } = await (await serverApi()).GET("/api/v1/admin/product-requests", { params: { query: { status } } });
  if (response.status === 403) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  if (!data) return <p role="alert" className="font-semibold text-clay">{t.apiErrors.unknown}</p>;
  const text = { admin: a, apiErrors: t.apiErrors };
  const names = { open: fill(a.askedOpen, { count: data.open }), to_call: fill(a.askedToCall, { count: data.to_call }), answered: a.askedAnswered };
  const none = { open: a.askedNone, to_call: a.askedNoneToCall, answered: a.askedNoneAnswered };
  const way = (one: Asked) => [
    one.signed_in ? (one.answer === null ? a.askedSignedIn : one.answer === "called" ? null : a.askedWasTold) : null,
    one.left_number ? a.askedLeftNumber : one.says_how_to_reach ? a.askedInWords : null,
  ].filter(Boolean).join(" · ") || (one.signed_in ? null : a.askedNoWay);
  const said = (one: Asked) => {
    if (!one.answered_at) return null;
    const words = one.answer === "added" ? a.askedAnswer_added : one.answer === "called" ? a.askedAnswer_called : a.askedAnswer_not_yet;
    return fill(words, { date: formatDateTime(one.answered_at, lang) });
  };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{a.askedTitle}</h1>
      <p className="max-w-3xl text-sm text-slate">{a.askedLead}{data.sees_numbers ? ` ${a.askedLeadNumbers}` : ""}</p>
      <nav aria-label={a.statusFilter} className="flex flex-wrap gap-2">
        {TABS.filter((one) => one !== "to_call" || data.sees_numbers).map((one) => (
          <PageLink key={one} href={`/${lang}/admin/asked-for${one === "open" ? "" : `?status=${one}`}`} aria-current={one === status ? "page" : undefined} className={one === status ? CHIP_CHOSEN : CHIP}>
            {names[one]}
          </PageLink>
        ))}
      </nav>
      {data.released.length ? (
        <Note as="section" aria-labelledby="released" data-released="" className="space-y-2">
          <h2 id="released" className={HEADING}>{a.askedReleasedTitle}</h2>
          <ul className="divide-y divide-line">{data.released.map((wish) => <li key={wish.id} className="py-2"><WithdrawWish wish={wish} t={text} /></li>)}</ul>
        </Note>
      ) : null}
      {data.groups.length === 0 ? <EmptyState title={none[status]} /> : null}
      <ul className="space-y-4" data-asked="">
        {data.groups.map((group) => {
          const [first] = group.requests;
          return (
            <li key={group.id} className={`${CARD} space-y-3 p-4`}>
              <div className="space-y-1">
                <h2 className={`${HEADING} wrap-anywhere`}>{group.words}</h2>
                <p className="text-sm text-slate">{fill(a.askedCount, { count: group.asked })} · {fill(a.askedWhen, { first: formatDateTime(group.first_at, lang), last: formatDateTime(group.last_at, lang) })}</p>
                {status === "answered" ? <Answer one={first!} words={said(first!)} lang={lang} /> : null}
              </div>
              <ul className="divide-y divide-line">
                {group.requests.map((one) => (
                  <li key={one.id} className="space-y-1 py-2">
                    {/* Their own words where they are not the heading's: "S23" and "s 23" are one wish. */}
                    {one.query === group.words ? null : <p className="font-semibold wrap-anywhere">{one.query}</p>}
                    {one.note ? <p className="whitespace-pre-line wrap-anywhere">{one.note}</p> : null}
                    <p className="text-sm text-slate">{[formatDateTime(one.created_at, lang), way(one), one.called_before_at ? fill(a.askedCalledBefore, { date: formatDateTime(one.called_before_at, lang) }) : null, one.called_at ? fill(a.askedCalledOn, { date: formatDateTime(one.called_at, lang) }) : null].filter(Boolean).join(" · ")}</p>
                    {/* Who is called hears what everybody was told: each may have another answer. */}
                    {status === "to_call" ? <Answer one={one} words={said(one)} lang={lang} /> : null}
                    {one.says_how_to_reach && data.sees_numbers ? <AskedNumber requestId={one.id} toCall={one.to_call || (one.left_number && one.answer === null)} answer={one.answer as "added" | "not_yet" | "called" | null} of={`${one.query}, ${formatDateTime(one.created_at, lang)}`} t={text} /> : null}
                  </li>
                ))}
              </ul>
              {group.more_requests ? <p className="text-sm text-slate">{fill(a.askedMoreRequests, { count: group.more_requests })}</p> : null}
              {/* Those who were told "not yet" hear it when MarkX has it after all (D-145). */}
              {status === "answered" && first!.answer === "not_yet" ? (
                <section aria-label={a.askedLater} className="space-y-2 border-t border-line pt-3">
                  <h3 className="font-bold">{a.askedLater}</h3>
                  <p className="text-sm text-slate">{a.askedLaterNote}</p>
                  <AnswerAsked requestId={group.id} seenUntil={group.last_at} later t={text} />
                </section>
              ) : null}
              {status === "open" ? (
                <div className="grid gap-4 border-t border-line pt-3 md:grid-cols-2">
                  <AnswerAsked requestId={group.id} seenUntil={group.last_at} t={text} />
                  <section aria-label={a.askedShopsTitle} className="space-y-2">
                    <h3 className="font-bold">{a.askedShopsTitle}</h3>
                    <ReleaseWish requestId={group.id} words={group.words} t={text} />
                  </section>
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      {data.more ? <p className="text-sm text-slate">{a.askedMoreGroups}</p> : null}
    </div>
  );
}
