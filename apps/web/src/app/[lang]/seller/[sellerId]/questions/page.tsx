import { notFound } from "next/navigation";

import { EmptyState } from "@/components/EmptyState";
import { More } from "@/components/More";
import { PageLink } from "@/components/PageLink";
import { ReportForm } from "@/components/ReportForm";
import { AnswerForm } from "@/components/seller/AnswerForm";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import type { components } from "@/lib/api/schema";
import { formatDateTime } from "@/lib/format";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { reportTexts } from "@/lib/report";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/questions">) => shopTitled(params, (t) => t.questions.shopTitle);

const PER_PAGE = 20;

// What buyers ask this shop before they order (D-172): what waits first, then what it has
// answered. Never who asks. The API checks every answer again.
/** So many that wait at first, and with each "more" (D-193). */
const STEP = 100;

export default async function SellerQuestionsPage({ params, searchParams }: PageProps<"/[lang]/seller/[sellerId]/questions">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const { before: raw, more } = await searchParams;
  const many = askedMore(more, STEP);
  const before = (Array.isArray(raw) ? raw[0] : raw) ?? "";
  const t = await getMessages(lang);
  const q = t.questions;
  const found = allowed(await (await serverApi()).GET("/api/v1/seller/{seller_id}/questions", {
    params: { path: { seller_id: sellerId }, query: { lang, waiting: many, limit: PER_PAGE, before: /^[0-9a-f-]{36}$/.test(before) ? before : undefined } },
  }));
  if (!found) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const words = { questions: { answer: q.answer, answerHint: q.answerHint, answerSend: q.answerSend, answerChange: q.answerChange, answerSaved: q.answerSaved }, apiErrors: t.apiErrors };
  const report = reportTexts(t);
  // Owner and managers say no to somebody, and report the person there (D-216).
  const runs = (await shopRefuses(sellerId, "edit_store")) === null;
  const one = (question: components["schemas"]["ShopQuestionOut"]) => (
    <li key={question.id} className={`${CARD} space-y-2 p-4`} data-question={question.id}>
      <p><PageLink href={`/${lang}/p/${question.product_slug}`} className={LINK}><span lang={langOf(question.product_name, lang)} className="wrap-anywhere">{question.product_name}</span></PageLink></p>
      <p lang={langOf(question.question, lang)} className="text-lg font-semibold whitespace-pre-line wrap-anywhere">{question.question}</p>
      <p className="text-sm text-slate">{formatDateTime(question.asked_at, lang)} · {question.only_for_me ? q.shopPrivate : q.shopPublic}</p>
      <AnswerForm sellerId={sellerId} questionId={question.id} current={question.answer} t={words} />
      <ReportForm target={{ type: "question", id: question.id }} t={report} />
      {runs ? <p><PageLink href={`/${lang}/seller/${sellerId}/refused?question=${question.id}`} className={LINK}>{t.refusing.toThisQuestion}</PageLink></p> : null}
    </li>
  );
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{q.shopTitle}</h1>
      <p className="max-w-prose text-slate">{q.shopLead}</p>
      <section aria-labelledby="waiting" className="space-y-3">
        <h2 id="waiting" className={HEADING}>{q.shopWaiting}{found.waiting_count ? ` (${found.waiting_count})` : ""}</h2>
        {found.waiting.length ? <ul id="waiting-questions" className="space-y-3">{found.waiting.map(one)}</ul> : <EmptyState title={q.shopWaitingNone} />}
        <More path={`/${lang}/seller/${sellerId}/questions`} list="waiting-questions" shown={found.waiting.length} many={many} step={STEP} there={found.waiting_count > found.waiting.length} t={t} />
      </section>
      <section aria-labelledby="answered" className="space-y-3">
        <h2 id="answered" className={HEADING}>{q.shopAnswered}</h2>
        {found.answered.length ? <ul className="space-y-3">{found.answered.map(one)}</ul> : <p className="text-slate">{q.shopAnsweredNone}</p>}
        {found.answered.length === PER_PAGE ? <p><PageLink href={`/${lang}/seller/${sellerId}/questions?before=${found.answered.at(-1)?.id}#answered`} className={LINK}>{q.older}</PageLink></p> : null}
      </section>
    </div>
  );
}
