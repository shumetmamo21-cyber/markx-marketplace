// D-142: the guide for shops and the Help page say only what is so. Their numbers are the
// rules' own, and a button they name is written as it stands on its page.
import { existsSync } from "node:fs";

import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import type { components } from "./api/schema";
import { guideSteps, helpAnswers, helpGroups } from "./guide";
import type { Messages } from "./i18n";
import { BRAND } from "@/lib/brand";

type Rules = components["schemas"]["HelpOut"];
// Numbers that stand nowhere else, so that one taken from another rule is seen.
const RULES: Rules = {
  support_contact: "", problem_window_hours: 101, problem_answer_hours: 181, problem_do_days: 182, problem_silent_days: 183, response_window_minutes: 103, after_opening_minutes: 191, response_reminder_minutes: 102,
  business_open_hour: 7, business_close_hour: 21, fulfilment_days: 104, handover_attempts: 105, received_answer_days: 106,
  digital_silence_hours: 107, cancellations_before_pause: 108, cancellation_pause_hours: 109, price_sinks_after_days: 110,
  price_hidden_after_days: 111, price_warning_days: [13, 12], photos_at_most: 112, individuals_may_sell: false, sellers_by_invitation: false,
  level_to_be_seen: 2, guests_may_order: true, guests_may_collect: false, guest_order_at_most_santim: 11_300, guest_open_orders: 114, guest_pieces_of_product: 117, guest_pieces_of_shop: 118, confirmed_order_at_most_santim: 11_900, confirmed_open_orders: 120, fee_rate_bps: 250, fee_cap_santim: 11_500,
  bill_due_days: 116, bill_pause_after_days: 117, bill_rest_days: 139, free_months: 118, free_months_last_day: "2027-03-31", telegram_sign_in_minutes: 119, telegram_removal_days: 120,
  telegram_removal_wait_days: 121, emails_are_sent: true, digital_answer_days: 122, digital_look_again_days: 123, made_to_order_days_at_most: 124,
  document_link_minutes: 125, export_days_at_most: 126, longest_wait_days: 129, away_days_at_most: 130, delivery_at_most_santim: 13_500, markx_delivery_prices: "none", away_after_unanswered: 131, questions_a_day: 132, question_asker_days: 133, question_waits_hours: 134, telegram_proof_minutes: 127, wrong_checks_days: 128,
};
const LANGS = [["en", en as Messages], ["am", am as Messages]] as const;
const said = (parts: { lines: string[] }[]) => parts.flatMap((part) => part.lines).join("\n");
const guide = (changes: Partial<Rules> = {}) => said(guideSteps(en as Messages, "en", { ...RULES, ...changes }));
const help = (changes: Partial<Rules> = {}) => said(helpAnswers(en as Messages, "en", { ...RULES, ...changes }));

describe("the guide for shops", () => {
  it("has the founder's steps, each with sentences and a picture in both languages", () => {
    for (const [lang, t] of LANGS) {
      const steps = guideSteps(t, lang, RULES);
      expect(steps.map((step) => step.id)).toEqual(["open", "send", "product", "price", "answer", "questions", "pack", "code", "pay", "confirm", "digital", "fee", "never"]);
      for (const step of steps) {
        expect(step.lines.length, step.id).toBeGreaterThan(1);
        expect(existsSync(new URL(`../../public/guide/${step.id}-${lang}.webp`, import.meta.url)), `${step.id}-${lang}`).toBe(true);
      }
    }
  });

  it("takes every number from its own rule", () => {
    const text = guide();
    for (const sentence of [
      "you can add up to 112.",
      "You have 103 minutes to answer. An order that comes while you are closed, or shortly before, you can answer until you have been open for 191 minutes again. A new shop begins with Monday to Saturday from 7:00 to 21:00.",
      "waits for longer than 134 hours", "at most 130 days ahead", "After 131 orders in a row without an answer",
      `${BRAND} reminds you once, 102 minutes before the end.`,
      "do not send or hand over within 104 days is cancelled",
      "After 105 wrong codes",
      "or 101 hours after the delivery when no problem was reported",
      `nobody has confirmed a price for 111 days, ${BRAND} takes the product off sale`,
      "After 110 days it already stands lower",
      "You are told 13 days before, and again 12 days before.",
      "Answer within 107 hours.",
      `${BRAND} takes 2.5% of the price of the goods, and never more than ETB 115 for one order.`,
      `approves by 31 Mar 2027 pays no ${BRAND} fee on the sales that are completed in its first 118 months`,
      "You have 116 days to pay. An unpaid bill stops new orders 117 days after that",
      `When only a part came, you have at least 139 days for the rest. You get these days once for each bill: a later part gives no new ones. ${BRAND} can give you more time for a bill`,
      `${BRAND} staff check every application and see your shop: on a visit, or in a video call`,
      `It may cost at most ETB 135, and ${BRAND} takes nothing of it.`,
      "A business with a licence and a tax number (TIN) can apply.",
    ]) expect(text).toContain(sentence);
    expect(text).not.toContain("single person");
    const amharic = said(guideSteps(am as Messages, "am", RULES));
    for (const sentence of [
      "መልስ ለመስጠት 103 ደቂቃ አለዎት። ዝግ ሳሉ ወይም ሊዘጉ ሲሉ ለመጣ ትዕዛዝ፣ እንደገና ከከፈቱ በኋላ 191 ደቂቃ ክፍት እስከሚቆዩ ድረስ መልስ መስጠት ይችላሉ። አዲስ ሱቅ ከሰኞ እስከ ቅዳሜ ከጥዋቱ 1:00 እስከ ምሽቱ 3:00 ክፍት ሆኖ ይጀምራል", "ቢበዛ ከዛሬ ጀምሮ እስከ 130 ቀናት", "131 ትዕዛዞች በተከታታይ", "ከ134 ሰዓታት በላይ", "ከማለቁ 102 ደቂቃ በፊት", "በ104 ቀናት ውስጥ ያልላኩት", "ከ105 የተሳሳቱ", "ከደረሰ 101 ሰዓታት በኋላ",
      "ለ111 ቀናት ማንም", "ከ110 ቀናት በኋላ", "ከ13 ቀናት በፊት፣ እንደገናም ከ12 ቀናት በፊት", "በ107 ሰዓታት ውስጥ", "ከዕቃው ዋጋ 2.5% ይወስዳል፣ ለአንድ ትዕዛዝ ከ115 ብር", "በመጀመሪያዎቹ 118 ወራት",
      "ለመክፈል 116 ቀናት አለዎት። ያልተከፈለ የሂሳብ መጠየቂያ ከዚያ 117 ቀናት በኋላ", "ለቀሪው ቢያንስ 139 ቀናት", "እስከ 112 መጨመር", "ቢበዛ 135 ብር ሊሆን ይችላል",
    ]) expect(amharic).toContain(sentence);
  });

  it("leaves out what is not so now", () => {
    expect(guide({ free_months: null, free_months_last_day: null })).not.toContain("pays no fee");
    expect(guide({ fee_cap_santim: null })).toContain(`${BRAND} takes 2.5% of the price of the goods. It takes`);
    for (const rate of [0, null]) {
      expect(guide({ fee_rate_bps: rate })).toContain(`${BRAND} takes no fee now.`);
      expect(guide({ fee_rate_bps: rate })).not.toMatch(/0%|bill/);
    }
    expect(guide({ level_to_be_seen: 1 })).not.toMatch(/visit|video/);
    // Nobody but a business reaches the level at which buyers see a shop.
    expect(guide({ individuals_may_sell: true })).not.toContain("single person");
    const both = guide({ individuals_may_sell: true, level_to_be_seen: 1 });
    for (const words of ["or a single person, can apply", "as a single person, the owner’s ID is enough"]) expect(both).toContain(words);
    expect(guide()).not.toContain("invited");
    expect(guide({ sellers_by_invitation: true })).toContain(`For now only a shop that ${BRAND} has invited can apply.`);
    for (const [business_open_hour, business_close_hour] of [[20, 8], [8, 8], [0, 24]] as const) {
      expect(guide({ business_open_hour, business_close_hour })).toContain("A new shop begins with day and night from Monday to Saturday.");
    }
    // MarkX's own price in Addis Ababa is promised only where staff have set one (D-182).
    expect(guide()).toContain("nothing of your shop is brought to anybody");
    expect(guide()).not.toMatch(new RegExp(String.raw`${BRAND} has a price|${BRAND}’s price`));
    for (const markx_delivery_prices of ["some", "everywhere"] as const) expect(guide({ markx_delivery_prices })).toContain(`the areas for which ${BRAND} has a price`);
    expect(guide({ away_after_unanswered: 0 })).not.toContain("in a row");
    // Two hours, as MarkX ships it, and one (D-184).
    expect(guide({ after_opening_minutes: 120 })).toContain("until you have been open for 2 hours again");
    expect(guide({ after_opening_minutes: 60 })).toContain("until you have been open for 1 hour again");
    expect(guide({ response_reminder_minutes: 103 })).not.toContain("reminds you");
    expect(guide({ price_sinks_after_days: 111 })).not.toContain("stands lower");
    expect(guide({ price_warning_days: [1] })).toContain("You are told 1 day before.");
    expect(guide({ price_warning_days: [] })).not.toContain("You are told");
  });
});

describe("Help", () => {
  it("answers what people ask, each number from its own rule", () => {
    for (const [lang, t] of LANGS) {
      const ids = helpAnswers(t, lang, RULES).map((answer) => answer.id);
      expect(ids).toEqual(["order", "guest", "lost-order", "delivery", "pay", "code", "no-answer", "hours", "ask", "cancel", "problem", "received", "digital", "sign-in", "telegram", "lost-telegram", "hide", "data", "sell"]);
    }
    const text = help();
    for (const sentence of [
      "The shop sends the order, and you pay when it is there.",
      "At most ETB 113 for one order, 117 of one product, 118 of one shop, and at most 114 orders open at a time.",
      "for up to ETB 119, and have at most 120 orders open at a time.",
      "A shop has 103 minutes to answer. When you order while it is closed, or shortly before it closes, it can answer until it has been open for 191 minutes again.", "No order waits longer than 129 days for a shop to open",
      `You can ask 132 questions a day. After 133 days ${BRAND} no longer knows who asked.`,
      "Whoever cancels 108 orders within 109 hours",
      "within 101 hours of receiving it",
      "on the page of the order, within 106 days.",
      "not answer within 107 hours?",
      "within 119 minutes",
      "for 120 days a link in an email",
      "you have to wait 121 days first",
    ]) expect(text).toContain(sentence);
    const amharic = said(helpAnswers(am as Messages, "am", RULES));
    for (const sentence of ["ቢበዛ 113 ብር", "ቢበዛ 114 ገና ያልተጠናቀቁ", "103 ደቂቃ አለው። ሱቁ ዝግ ሳለ ወይም ሊዘጋ ሲል ካዘዙ፣ እንደገና ከተከፈተ በኋላ 191 ደቂቃ ክፍት", "ከ129 ቀናት በላይ አይጠብቅም", "በቀን 132 ጥያቄዎች", "ከ133 ቀናት በኋላ", "በ109 ሰዓታት ውስጥ 108 ትዕዛዞችን", "በ101 ሰዓታት", "በ106 ቀናት", "በ107 ሰዓታት", "በ119 ደቂቃ", "ለ120 ቀናት", "መጀመሪያ 121 ቀናት"]) expect(amharic).toContain(sentence);
  });

  it("has every answer in one group, and the places that the foot of each page leads to", () => {
    for (const [lang, t] of LANGS) {
      const answers = helpAnswers(t, lang, RULES);
      const groups = helpGroups(t, answers);
      expect(groups.flatMap((group) => group.answers.map((answer) => answer.id)).sort()).toEqual(answers.map((answer) => answer.id).sort());
      expect(groups.map((group) => group.id)).toEqual(expect.arrayContaining(["delivery-and-payment", "returns-and-problems"]));
    }
    // Without the rules there is less to say, and no title stands over nothing.
    for (const group of helpGroups(en as Messages, helpAnswers(en as Messages, "en", undefined))) expect(group.answers.length, group.id).toBeGreaterThan(0);
  });

  it("leaves out what is not so now", () => {
    expect(help({ guests_may_order: false })).not.toContain("Order as a guest");
    expect(help({ guests_may_collect: true })).toContain("or you collect it where the shop offers that");
    expect(help({ guests_may_collect: true })).toContain("You can do that without an account too.");
    expect(help()).not.toContain("without an account too");
    expect(help()).not.toContain("price of its own");
    expect(help({ markx_delivery_prices: "some" })).toContain(`In some areas of Addis Ababa ${BRAND} has a price of its own.`);
    expect(help({ markx_delivery_prices: "everywhere" })).toContain(`In Addis Ababa ${BRAND} has a price of its own for each area.`);
    expect(help()).not.toContain("invited");
    expect(help({ sellers_by_invitation: true })).toContain(`only a shop that ${BRAND} has invited`);
    const noEmail = help({ emails_are_sent: false });
    expect(noEmail).not.toMatch(/link in an email|confirm the address/);
    expect(noEmail).toContain(`Then contact ${BRAND} support with the code`);
    expect(help({ telegram_removal_wait_days: 0 })).not.toContain("have to wait 0");
    // Without the rules nothing with a number is said, and nothing half.
    for (const [lang, t] of LANGS) {
      const bare = helpAnswers(t, lang, undefined);
      expect(bare.length).toBeGreaterThan(4);
      expect(said(bare)).not.toMatch(/\d/);
    }
  });
});

describe("both", () => {
  it("have no number of their own, and no gap", () => {
    for (const [lang, t] of LANGS) {
      const written = Object.entries({ ...t.guide, ...t.help }).filter(([, words]) => /\d/.test(words.replace(/\{\w+\}/g, "")));
      expect(written, lang).toEqual([]);
      const text = `${said(guideSteps(t, lang, RULES))}\n${said(helpAnswers(t, lang, RULES))}`;
      expect(text).not.toMatch(/[{}]|undefined|null|NaN/);
    }
  });

  it("speak of one as one", () => {
    const one = { ...RULES, problem_window_hours: 1, response_window_minutes: 21, response_reminder_minutes: 1, fulfilment_days: 1, received_answer_days: 1, digital_silence_hours: 1, cancellations_before_pause: 1, cancellation_pause_hours: 1, price_sinks_after_days: 1, bill_due_days: 1, bill_pause_after_days: 1, bill_rest_days: 1, free_months: 1, telegram_removal_days: 1, telegram_removal_wait_days: 1, guest_open_orders: 1, telegram_sign_in_minutes: 1, price_warning_days: [3, 1] };
    const [english, amharic] = LANGS.map(([lang, t]) => `${said(guideSteps(t, lang, one))}\n${said(helpAnswers(t, lang, one))}`);
    expect(english).not.toMatch(/\b1 (minute|hour|day|month|order)s/);
    expect(english).toContain("again 1 day before");
    expect(english).toContain("You have 21 minutes");
    expect(amharic).not.toMatch(/(?<!\d)1 (ቀናት|ሰዓታት|ወራት|ትዕዛዞችን)/);
    expect(amharic).toContain("ከ1 ቀን በፊት");
  });

  // Where each button or menu that a sentence names stands, in the order of the sentence.
  const NAMED: Record<string, string[]> = {
    "guide.send1": ["sending.title"], "help.deliveryText": ["town.deliverTo"],
  "guide.askWhat": ["questions.shopTitle"], "guide.askNot": ["questions.shopTitle"], "help.askText": ["questions.ask", "questions.onlyForMe"],
  "guide.openSteps": ["firstSteps.title"],
  "guide.productPhotos": ["listings.photoMakeFirst", "listings.photoOut"],
  "guide.productNext": ["listings.another"],
    "guide.open1": ["menu.becomeSeller"], "guide.open4": ["seller.navPayout", "seller.submit"], "guide.product1": ["seller.navListings", "listings.new"],
    "guide.product3": ["listings.publish"], "guide.product5": ["seller.navAddOffer"], "guide.product6": ["listings.new"], "guide.price1": ["seller.navOffers", "seller.save"], "guide.price2": ["product.outOfStock"],
    "guide.price4": ["seller.pause", "seller.resume"], "guide.price5": ["seller.navOffers", "seller.priceListTitle"], "guide.answer2": ["seller.confirm"], "guide.answerHours": ["hours.menu"], "guide.answerAway": ["hours.awayGo", "hours.back"], "guide.answer3": ["seller.decline"], "guide.pack1": ["seller.markReady", "seller.dispatch", "riderLink.send"],
    "guide.pack3": ["seller.deliveryFailed", "seller.returned"], "guide.code2": ["seller.handover"], "guide.pay2": ["seller.recordPayment"], "guide.pay3": ["orders.received"],
    "guide.confirm3": ["seller.checkIn"], "guide.digital2": ["digitalPay.navLabel"], "guide.digital3": ["digitalPay.havePaid"], "guide.digital4": ["digital.release", "digitalPay.sayNotReceived"],
    "guide.answerRefuse": ["refusing.nav"], "help.hideText": ["hidden.shop", "hidden.person", "hidden.title", "account.helpTitle"],
    "guide.digital5": ["digitalPay.sayNotReceived"], "guide.fee4": ["seller.navBills"], "guide.fee5": ["billPay.havePaid"],
    "help.problemText": ["menu.orders", "orders.problem", "orders.received"], "help.guestText": ["guest.orderAsGuest"], "help.cancelText": ["orders.cancel"],
    "help.receivedTitle": ["received.title"], "help.receivedText": ["received.yes", "received.no"], "help.digitalText": ["digitalPay.havePaid", "digitalPay.help"],
    "help.telegramText": ["email.continueTelegram"], "help.lostText": ["account.signInAndSecurity", "telegramOff.title"], "help.dataText": ["account.helpTitle", "account.privacyTitle", "leaving.accountLink"],
    "help.sellText": ["menu.becomeSeller"], "help.signInText": ["email.forgot"],
  };
  it("name each button as it stands on its page", () => {
    for (const [lang, t] of LANGS) {
      const at = (path: string) => path.split(".").reduce<unknown>((part, key) => (part as Record<string, unknown>)[key], t);
      for (const section of ["guide", "help"] as const) {
        for (const [key, words] of Object.entries(t[section])) {
          const named = [...words.matchAll(/[“«]([^”»]+)[”»]/g)].map(([, one]) => one);
          expect(named, `${lang} ${section}.${key}`).toEqual((NAMED[`${section}.${key}`] ?? []).map(at));
        }
      }
    }
  });
});
