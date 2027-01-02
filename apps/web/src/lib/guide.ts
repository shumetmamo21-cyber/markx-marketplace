import type { components } from "./api/schema";
import { formatClock, formatDate, formatPrice } from "./format";
import { fill, type Locale, type Messages } from "./i18n";
import { KEPT_HOURS } from "./listing-draft";

type Rules = components["schemas"]["HelpOut"];
type Texts = Pick<Messages, "guide" | "help">;

/** One step of the guide for shops: its name in an address and of its picture, its
 * title, and its sentences. */
export type GuideStep = { id: string; title: string; lines: string[] };

/** A number of one: "1 day", not "1 days". */
const ONE: Record<Locale, [RegExp, string][]> = {
  en: [[/\b1 (minute|hour|day|month|order)s\b/g, "1 $1"]],
  am: [[/(?<!\d)1 ቀናት/g, "1 ቀን"], [/(?<!\d)1 ሰዓታት/g, "1 ሰዓት"], [/(?<!\d)1 ወራት/g, "1 ወር"], [/(?<!\d)1 ትዕዛዞችን/g, "1 ትዕዛዝ"]],
};
const say = (lang: Locale, words: string, values: Record<string, string | number>) => ONE[lang].reduce((text, [many, one]) => text.replace(many, one), fill(words, values));

/** How long a shop has to be open again: "2 hours", or in minutes when they are no whole hours. */
const opened = (rules: Rules, lang: Locale) => {
  const minutes = rules.after_opening_minutes;
  const [hour, minute] = lang === "am" ? ["ሰዓት", "ደቂቃ"] : [minutes === 60 ? "hour" : "hours", "minutes"];
  return minutes % 60 === 0 ? `${minutes / 60} ${hour}` : `${minutes} ${minute}`;
};

/** The hours that a new shop begins with; null when they are the whole day
 * (`sellers/hours.py`: a span that is none counts as all day). */
const clock = (rules: Rules, lang: Locale) => rules.business_open_hour < rules.business_close_hour && rules.business_close_hour - rules.business_open_hour < 24
  ? { open: formatClock(rules.business_open_hour, lang), close: formatClock(rules.business_close_hour, lang) } : null;

/** "Selling on MarkX, step by step" (D-142). Every number is a rule's own, as the API
 * reads it now; a sentence about something that is switched off is not there. */
export function guideSteps(t: Texts, lang: Locale, rules: Rules): GuideStep[] {
  const g = t.guide;
  const [first, second] = rules.price_warning_days;
  const hours = clock(rules, lang);
  const fee = rules.fee_rate_bps ? `${rules.fee_rate_bps / 100}%` : null;
  // Buyers see no shop below that level, and a single person cannot reach the second.
  const persons = rules.individuals_may_sell && rules.level_to_be_seen < 2;
  const steps: [string, string, (string | null)[]][] = [
    ["open", g.openTitle, [
      g.open1, rules.sellers_by_invitation ? g.openInvite : null, persons ? g.open2both : g.open2, g.open3, persons ? g.open3person : null, g.open4,
      rules.level_to_be_seen >= 2 ? g.open5visit : g.open5, g.openSteps,
    ]],
    ["send", g.sendTitle, [g.send1, g.send2, rules.markx_delivery_prices === "none" ? g.send3 : g.send3markx, fill(g.send4, { most: formatPrice(rules.delivery_at_most_santim, lang) })]],
    ["product", g.productTitle, [fill(g.product1, { photos: rules.photos_at_most }), g.productPhotos, g.product2, g.product3, g.productUnit, g.product4, g.productNext, say(lang, g.productKept, { hours: KEPT_HOURS }), g.product5, g.product6]],
    ["price", g.priceTitle, [g.price1, g.price2, g.price3, g.price4, g.price5]],
    ["answer", g.answerTitle, [
      say(lang, hours ? g.answer1 : g.answer1always, { minutes: rules.response_window_minutes, opened: opened(rules, lang), ...hours }),
      // There is no reminder when it would come before the order does.
      rules.response_reminder_minutes < rules.response_window_minutes ? say(lang, g.answerReminder, { reminder: rules.response_reminder_minutes }) : null,
      g.answerHours, g.answerRest, say(lang, g.answerAway, { days: rules.away_days_at_most }),
      g.answer2, g.answer3, g.answer4, g.answerRefuse, rules.away_after_unanswered ? say(lang, g.answerPass, { orders: rules.away_after_unanswered }) : null, g.answer5, rules.emails_are_sent ? g.answer5email : null, g.answer5made,
    ]],
    ["questions", g.askTitle, [g.askWhat, g.askWho, g.askNot, say(lang, g.askWaits, { hours: rules.question_waits_hours })]],
    ["pack", g.packTitle, [g.pack1, g.packLate, g.pack2, g.pack3, say(lang, g.pack4, { days: rules.fulfilment_days })]],
    ["code", g.codeTitle, [g.code1, g.code2, fill(g.code3, { attempts: rules.handover_attempts }), g.code4]],
    ["pay", g.payTitle, [g.pay1, g.pay2, say(lang, g.pay3, { hours: rules.problem_window_hours }), say(lang, g.pay4, { hours: rules.problem_answer_hours }), say(lang, g.pay5, { days: rules.problem_do_days }), g.pay6]],
    ["confirm", g.confirmTitle, [
      say(lang, g.confirm1, { days: rules.price_hidden_after_days }),
      rules.price_sinks_after_days < rules.price_hidden_after_days ? say(lang, g.confirmSinks, { sinks: rules.price_sinks_after_days }) : null,
      first && second ? say(lang, g.confirm2, { first, second }) : first ? say(lang, g.confirm2one, { first }) : null,
      g.confirm3,
    ]],
    ["digital", g.digitalTitle, [g.digital1, g.digital2, g.digital3, g.digital4, say(lang, g.digital5, { hours: rules.digital_silence_hours })]],
    ["fee", g.feeTitle, fee === null ? [g.fee0] : [
      rules.fee_cap_santim === null ? fill(g.fee1open, { rate: fee }) : fill(g.fee1, { rate: fee, cap: formatPrice(rules.fee_cap_santim, lang) }),
      g.fee2,
      rules.free_months && rules.free_months_last_day ? say(lang, g.fee3, { months: rules.free_months, date: formatDate(rules.free_months_last_day, lang) }) : null,
      say(lang, g.fee4, { due: rules.bill_due_days, pause: rules.bill_pause_after_days }),
      g.fee5, say(lang, g.fee6, { rest: rules.bill_rest_days }),
    ]],
    ["never", g.neverTitle, [g.never1, g.never2]],
  ];
  return steps.map(([id, title, lines]) => ({ id, title, lines: lines.filter((line) => line) as string[] }));
}

/** What buyers ask (D-118, D-142). Without the rules only what needs no number. */
export function helpAnswers(t: Texts, lang: Locale, rules: Rules | undefined): GuideStep[] {
  const h = t.help;
  const answers: [string, string, (string | null)[]][] = [["order", h.orderTitle, [h.orderText]]];
  if (rules?.guests_may_order) {
    answers.push(["guest", h.guestTitle, [
      h.guestText, rules.guests_may_collect ? h.guestCollect : h.guestDoor,
      say(lang, h.guestLimits, { amount: formatPrice(rules.guest_order_at_most_santim, lang), product: rules.guest_pieces_of_product, shop: rules.guest_pieces_of_shop, orders: rules.guest_open_orders }),
      say(lang, h.guestConfirmed, { more: formatPrice(rules.confirmed_order_at_most_santim, lang), orders: rules.confirmed_open_orders }), h.guestLink,
    ]], ["lost-order", h.lostOrderTitle, [h.lostOrderText]]);
  }
  answers.push(["delivery", h.deliveryTitle, [
    h.deliveryText, rules?.guests_may_order && rules.guests_may_collect ? h.deliveryGuest : null,
    // Only where staff have set a price is one promised (D-182).
    rules?.markx_delivery_prices === "everywhere" ? h.deliveryMarkx : rules?.markx_delivery_prices === "some" ? h.deliveryMarkxSome : null, h.deliveryFar, h.deliveryLate,
  ]], ["pay", h.payTitle, [h.payText]], ["code", h.codeTitle, [h.codeText, h.codeLost]]);
  if (rules) {
    answers.push(
      ["no-answer", h.noAnswerTitle, [say(lang, h.noAnswerClock, { minutes: rules.response_window_minutes, opened: opened(rules, lang) }), h.noAnswerText]],
      ["hours", h.hoursTitle, [say(lang, h.hoursText, { days: rules.longest_wait_days })]],
      ["ask", h.askTitle, [say(lang, h.askText, { count: rules.questions_a_day, days: rules.question_asker_days })]],
      ["cancel", h.cancelTitle, [say(lang, h.cancelText, { count: rules.cancellations_before_pause, hours: rules.cancellation_pause_hours })]],
      ["problem", h.problemTitle, [say(lang, h.problemText, { hours: rules.problem_window_hours, answer: rules.problem_answer_hours })]],
      ["received", h.receivedTitle, [say(lang, h.receivedText, { days: rules.received_answer_days })]],
      ["digital", h.digitalTitle, [say(lang, h.digitalText, { hours: rules.digital_silence_hours })]],
    );
  }
  answers.push(["sign-in", h.signInTitle, [h.signInText]]);
  if (rules) {
    answers.push(
      // Neither stands there where Telegram is switched off: then they have no title (D-200).
      ["telegram", h.telegramTitle, [say(lang, h.telegramText, { minutes: rules.telegram_sign_in_minutes })]],
      // A link by email can bring it back only where MarkX sends emails.
      ["lost-telegram", h.lostTitle, rules.emails_are_sent
        ? [h.lostText, say(lang, h.lostConfirmed, { days: rules.telegram_removal_days }), h.lostNotConfirmed, rules.telegram_removal_wait_days ? say(lang, h.lostWait, { wait: rules.telegram_removal_wait_days }) : null, h.lostAdd]
        : [h.lostText, h.lostStaff, rules.telegram_removal_wait_days ? say(lang, h.lostWait, { wait: rules.telegram_removal_wait_days }) : null, h.lostAddStaff]],
    );
  }
  answers.push(["hide", h.hideTitle, [h.hideText, h.hideRefused]], ["data", h.dataTitle, [h.dataText]], ["sell", h.sellTitle, [rules?.sellers_by_invitation ? t.guide.openInvite : null, h.sellText]]);
  return answers.filter(([, title]) => title).map(([id, title, lines]) => ({ id, title, lines: lines.filter((line) => line) as string[] }));
}

/** The answers under what people look for at the foot of a page (D-179): the name of each group
 * in an address, its title, and what stands in it. */
export function helpGroups(t: Texts, answers: GuideStep[]): { id: string; title: string; answers: GuideStep[] }[] {
  const h = t.help;
  const groups: [string, string, string[]][] = [
    ["finding-and-ordering", h.groupOrdering, ["order", "guest", "lost-order", "hours", "ask"]],
    ["delivery-and-payment", h.groupDelivery, ["delivery", "pay", "code", "digital"]],
    ["returns-and-problems", h.groupProblems, ["problem", "no-answer", "cancel", "received"]],
    ["your-account", h.groupAccount, ["sign-in", "telegram", "lost-telegram", "hide", "data"]],
    ["selling", h.groupSelling, ["sell"]],
  ];
  return groups.map(([id, title, ids]) => ({ id, title, answers: ids.flatMap((one) => answers.filter((answer) => answer.id === one)) })).filter((group) => group.answers.length);
}
