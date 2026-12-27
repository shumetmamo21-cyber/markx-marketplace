import Link from "next/link";
import { notFound } from "next/navigation";

import { PutBackQuestion, TakeDownQuestion } from "@/components/admin/QuestionForms";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime, formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { staffTitled } from "@/lib/title";
import { CARD, CHIP, CHIP_CHOSEN, LINK } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/questions">) => staffTitled(params, (t) => t.questions.staffTitle);

const PAGE = 50;
const LISTS = ["answered", "waiting", "taken_down"] as const;

// What buyers asked shops, and what those answered (D-172), for the staff who handle reviews and
// reports. Never who asked.
export default async function QuestionsPage({ params, searchParams }: PageProps<"/[lang]/admin/questions">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const query = await searchParams;
  const which = LISTS.find((one) => one === query.which) ?? "answered";
  const before = typeof query.before === "string" && /^[0-9a-f-]{36}$/.test(query.before) ? query.before : undefined;
  // The one that a report is about, wherever it stands.
  const only = typeof query.question === "string" && /^[0-9a-f-]{36}$/.test(query.question) ? query.question : undefined;
  const t = await getMessages(lang);
  const q = t.questions;
  const answer = await (await serverApi()).GET("/api/v1/admin/questions", { params: { query: { which, before, question_id: only, limit: PAGE, lang } } });
  if (answer.response.status === 403) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const rows = found(answer);
  const words = { admin: t.admin, apiErrors: t.apiErrors, questions: { takeDown: q.takeDown, takeDownReason: q.takeDownReason, putBack: q.putBack } };
  const names = { answered: q.staffAnswered, waiting: q.staffWaiting, taken_down: q.staffDown };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{q.staffTitle}</h1>
      <p className="max-w-3xl text-sm text-slate">{q.staffLead}</p>
      <ul className="flex flex-wrap gap-2">
        {LISTS.map((one) => <li key={one}><Link href={`/${lang}/admin/questions?which=${one}`} aria-current={one === which && !only ? "page" : undefined} className={one === which && !only ? CHIP_CHOSEN : CHIP}>{names[one]}</Link></li>)}
      </ul>
      {rows.length === 0 ? <p className="text-slate">{q.staffNone}</p> : null}
      <ul className="space-y-3">
        {rows.map((one) => (
          <li key={one.id} className={`${CARD} space-y-2 p-4`} data-question={one.id}>
            <p className="text-sm text-slate">{fill(q.staffShop, { store: one.store_name, product: one.product_name })} · {formatDateTime(one.asked_at, lang)}{one.only_for_me ? ` · ${q.shopPrivate}` : ""}</p>
            <p lang={langOf(one.question, lang)} className="font-semibold whitespace-pre-line wrap-anywhere">{one.question}</p>
            {one.answer ? <p lang={langOf(one.answer, lang)} className="border-l-4 border-highland pl-3 whitespace-pre-line wrap-anywhere">{one.answer}</p> : null}
            <p className="flex flex-wrap gap-4 text-sm">
              <Link href={`/${lang}/p/${one.product_slug}#questions`} className={LINK}>{t.admin.viewProduct}</Link>
              <Link href={`/${lang}/s/${one.store_slug}`} className={LINK}>{t.admin.viewStore}</Link>
            </p>
            {one.taken_down_at ? (
              <>
                <p className="font-semibold text-clay">{fill(q.takenDown, { date: formatDay(one.taken_down_at, lang), reason: one.taken_down_reason ?? "" })}</p>
                <PutBackQuestion id={one.id} t={words} />
              </>
            ) : <TakeDownQuestion id={one.id} t={words} />}
          </li>
        ))}
      </ul>
      {rows.length === PAGE ? <Link href={`/${lang}/admin/questions?which=${which}&before=${rows.at(-1)?.id}`} className="inline-block min-h-12 rounded-card border border-highland px-4 py-3 font-semibold">{t.admin.older}</Link> : null}
    </div>
  );
}
