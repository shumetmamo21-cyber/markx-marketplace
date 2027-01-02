import type { components } from "@/lib/api/schema";
import { askTexts } from "@/lib/asked-words";
import { timeAgo } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { hideTexts, reportTexts } from "@/lib/report";
import { openingWords } from "@/lib/shop-hours";
import { BADGE, CARD, HEADING } from "@/lib/ui";
import { langOf } from "@/lib/words-lang";

import { AskShop } from "./AskShop";
import { HidePerson, HideShop } from "./HideThis";
import { PageLink } from "./PageLink";
import { ReportForm } from "./ReportForm";

type Asked = components["schemas"]["QuestionOut"];
type Mine = components["schemas"]["MyQuestionOut"];
type Offer = components["schemas"]["RankedOfferOut"];

function One({ one, lang, t, children }: { one: Asked; lang: Locale; t: Messages; children?: React.ReactNode }) {
  return (
    <li className={`${CARD} min-w-0 space-y-2 p-4`} data-question={one.id}>
      <p lang={langOf(one.question, lang)} className="font-semibold whitespace-pre-line wrap-anywhere">{one.question}</p>
      {one.answer ? (
        <div className="border-l-4 border-highland pl-3">
          <PageLink href={`/${lang}/s/${one.store_slug}`} className="inline-flex min-h-12 items-center text-sm font-bold wrap-anywhere hover:underline">{one.store_name}</PageLink>
          <p lang={langOf(one.answer, lang)} className="whitespace-pre-line wrap-anywhere">{one.answer}</p>
          {/* An answer is the shop's: whoever wants to read no more of it hides the shop (D-216). */}
          {"taken_down" in one ? null : <HideShop slug={one.store_slug} name={one.store_name} list={`/${lang}/hidden`} t={hideTexts(t)} />}
        </div>
      ) : <p className="text-sm text-slate"><span className="font-semibold wrap-anywhere">{one.store_name}</span>{"taken_down" in one && one.taken_down ? null : <> · {t.questions.waits}</>}</p>}
      <p className="text-sm text-slate">{fill(t.questions.asked, { ago: timeAgo(one.asked_at, lang) })}</p>
      {children}
    </li>
  );
}

/** Questions about a product and what shops answered, and "Ask the shop" (D-172). Nobody's name
 * stands here; what somebody asked stands first for them alone. */
export function Questions({ product, path, keep, offers, standing, mine, signedIn, lang, t }: { product: string; path: string; /** The version and the area that were chosen, for the way back. */ keep: string; offers: Offer[]; standing: Asked[]; mine: Mine[]; signedIn: boolean; lang: Locale; t: Messages }) {
  const q = t.questions;
  // Each shop once, in the order of the offers.
  const shops = [...new Map(offers.map((offer) => [offer.store_slug, { slug: offer.store_slug, name: offer.store_name, opening: offer.opening ? openingWords(offer.opening, lang, t.opening).words : undefined }])).values()];
  const own = new Set(mine.map((one) => one.id));
  const others = standing.filter((one) => !own.has(one.id));
  const report = reportTexts(t);
  const next = moreQuestions(standing.length);
  return (
    <section aria-labelledby="questions" className="space-y-3">
      <h2 id="questions" className={HEADING}>{q.title}</h2>
      <p className="max-w-prose text-sm text-slate">{q.lead}</p>
      {shops.length ? <AskShop product={product} shops={shops} signedIn={signedIn} signIn={`/${lang}/sign-in?next=${encodeURIComponent(`${path}${keep ? `?${keep}` : ""}#questions`)}`} t={askTexts(t)} /> : null}
      {mine.length ? (
        <>
          <h3 className="font-bold">{q.mine}</h3>
          <ul className="grid gap-3 lg:grid-cols-2">
            {mine.map((one) => (
              <One key={one.id} one={one} lang={lang} t={t}>
                {one.only_for_me ? <p className={BADGE}>{q.private}</p> : null}
                {one.taken_down ? <p className="text-sm font-semibold text-clay">{q.down}</p> : one.answer ? <ReportForm target={{ type: "question", id: one.id }} t={report} /> : null}
              </One>
            ))}
          </ul>
        </>
      ) : null}
      {others.length ? (
        <ul className="grid gap-3 lg:grid-cols-2">
          {others.map((one) => (
            <One key={one.id} one={one} lang={lang} t={t}>
              <HidePerson of={{ question_id: one.id }} list={`/${lang}/hidden`} t={hideTexts(t)} />
              <ReportForm target={{ type: "question", id: one.id }} writer="question_writer" t={report} />
            </One>
          ))}
        </ul>
      ) : mine.length ? null : <p className="text-sm">{q.none}</p>}
      {next ? <PageLink href={`${path}?${keep ? `${keep}&` : ""}questions=${next}#questions`} className="inline-flex min-h-12 items-center font-semibold text-highland hover:underline">{q.more}</PageLink> : null}
    </section>
  );
}

/** At first; "More questions" shows fifty, and then fifty more with each press (D-193). */
export const QUESTIONS_SHOWN = 6;
/** At most so many on the page of one product. */
const QUESTIONS_STEP = 50;
const MOST_QUESTIONS = 1_000;

/** How many the next press asks for, where the page is full. */
function moreQuestions(shown: number): number | null {
  if (shown === QUESTIONS_SHOWN) return QUESTIONS_STEP;
  return shown && shown < MOST_QUESTIONS && shown % QUESTIONS_STEP === 0 ? shown + QUESTIONS_STEP : null;
}

/** How many the address asks for. */
export function questionsAsked(more: string): number {
  const asked = Number.parseInt(more, 10) || 0;
  return asked < QUESTIONS_STEP ? QUESTIONS_SHOWN : Math.min(MOST_QUESTIONS, Math.ceil(asked / QUESTIONS_STEP) * QUESTIONS_STEP);
}
