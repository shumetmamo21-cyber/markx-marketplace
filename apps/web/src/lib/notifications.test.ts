import { describe, expect, it } from "vitest";

import am from "../../messages/am.json";
import en from "../../messages/en.json";
import { describeNotification, pricesText } from "./notifications";
import { BRAND, BRAND_AM } from "@/lib/brand";

// Every template the API sends (markx/*/service.py: notifications.notify,
// including the ones a condition chooses, like order.ready_for_collection).
// A new template in the API needs words here too.
const TEMPLATES = [
  "auth.new_sign_in", "auth.telegram_connected", "auth.phone_changed", "auth.email_added", "auth.password_changed", "auth.recovery_code_issued", "auth.recovery_cancelled", "dispute.decided", "dispute.decided_for_seller", "offer.removed_by_staff", "offer.restored_by_staff", "order.cancelled_by_buyer",
  "order.cancelled_not_fulfilled", "order.cancelled_not_fulfilled_for_seller", "order.completed",
  "order.completed_for_seller", "order.rider_handed_over_for_seller", "seller.orders_waited", "seller.rest_day", "order.pick_up_waits", "order.pick_up_last_days", "order.pick_up_last_days_for_seller", "order.not_sent_in_time", "order.not_sent_in_time_for_seller", "order.confirmed_by_phone", "order.confirmed_by_phone_for_seller", "order.rider_did_not_deliver_for_seller", "order.delivered", "order.delivery_failed", "order.delivery_failed_by_rider", "order.digital_confirmed", "order.digital_released", "order.expired_unanswered",
  "order.approaching_response_deadline", "order.handover_code_reissued", "order.next_best_offer", "order.out_for_delivery", "order.payment_recorded",
  "order.placed", "order.placed_for_seller", "order.problem_buyer_added", "order.problem_reported",
  "order.problem_reported_for_seller", "order.problem_seller_replied", "order.ready", "order.ready_for_collection",
  "order.refunded", "order.refunded_for_seller",
  "order.returned", "order.seller_confirmed", "order.seller_declined", "order.seller_did_not_answer",
  "report.resolved", "review.received_for_seller", "review.seller_replied", "seller.application_approved",
  "seller.application_rejected", "seller.documents_requested", "seller.member_added", "seller.payout_account_changed",
  "seller.reinstated", "seller.suspended", "seller.verification_level_changed", "seller.weekly_report",
  "order.digital_paid_for_seller", "order.digital_not_received", "order.digital_problem_for_seller", "order.digital_ended_unpaid", "order.digital_ended_nobody_paid", "seller.payment_details_changed",
  "bill.sent", "bill.overdue", "bill.paused", "bill.paid", "bill.overdue_nothing_came", "bill.paused_nothing_came", "bill.overdue_closed", "bill.unpaid_closed", "bill.paid_open_again", "bill.part_open_again", "seller.orders_paused", "seller.orders_resumed",
  "seller.invitation_accepted", "staff.invitation_accepted", "staff.invitation_confirmed", "invitation.not_confirmed",
  "order.did_you_get_it", "order.received_after_all_for_seller", "order.talk", "order.talk_for_seller", "order.decided_delivered", "order.decided_not_delivered",
  "order.decided_delivered_for_seller", "order.decided_not_delivered_for_seller", "account.data_request_answered",
  "auth.telegram_removal_started", "auth.telegram_removal_asked", "auth.telegram_removal_ended", "auth.telegram_removal_called_back", "auth.telegram_removal_refused", "auth.telegram_removed",
  "order.ended_by_staff", "order.ended_by_staff_for_seller",
  "seller.prices_ending", "seller.prices_hidden", "seller.prices_hidden_and_ending",
  "request.added", "request.not_yet",
  "order.sent_by_transport", "order.sent_to_another_town",
  "seller.away_unanswered", "seller.back_open", "question.asked_for_seller", "question.answered", "question.waits",
  "rules.buyers", "rules.privacy", "staff.order", "staff.orders_at_night",
  "seller.team_invited", "seller.team_link_ended", "seller.team_joined", "seller.team_put_back", "seller.team_taken_off", "seller.team_left",
  "staff.team_invited", "staff.team_link_ended", "staff.team_joined", "staff.team_role", "staff.team_taken_off", "staff.team_put_back", "staff.team_way_back", "staff.fee_rule", "staff.setting",
  "seller.product_added", "seller.product_merged", "seller.product_declined", "seller.paper_refused",
  "seller.you_taken_off", "staff.you_switched_off", "staff.you_switched_on", "staff.you_role",
];

describe("notifications", () => {
  it("name the shop whose part it is, in an order from several (D-181)", () => {
    const said = (params: object, lang: "en" | "am" = "en") => describeNotification((lang === "en" ? en : am) as unknown as Parameters<typeof describeNotification>[0], lang, { template: "order.delivered", params: { order_code: "MX-7K3F9Q", order_id: "o1", ...params } }).text;
    expect(said({ part_of_shop: "Alpha" })).toBe(`${said({})} This is about the part of Alpha. This order has parts from other shops too.`);
    expect(said({ part_of_shop: "Alpha" }, "am")).toContain("ስለ Alpha ክፍል");
    expect(said({})).not.toContain("other shops");
  });

  it("say on which day goods from another town should arrive (D-180)", () => {
    const params = { order_id: "o-1", order_code: "MX-ABC123", arrives_on: "2027-01-14" };
    const said = describeNotification(en, "en", { template: "order.sent_by_transport", params });
    expect(said).toEqual({ text: "Order MX-ABC123 is on its way by bus or another transport. It should arrive on 14 Jan 2027. With whom, the number to call and what to do then stand on its page.", href: "/en/orders/o-1" });
    const town = describeNotification(am, "am", { template: "order.sent_to_another_town", params });
    expect(town.text).toContain("6 ጥር 2019");
    expect(town.text).not.toContain("{");
  });
  it("say what came while the shop was closed, a day of rest, and until when an order is kept (D-184)", () => {
    const shop = { seller_id: "s-1" };
    const waited = (count: number) => describeNotification(en, "en", { template: "seller.orders_waited", params: { ...shop, count, until: "2026-12-30T07:30:00+00:00" } });
    expect(waited(4)).toEqual({ text: "4 orders came while your shop was closed, or just before. Please answer them by 30 Dec 2026, 10:30.", href: "/en/seller/s-1/orders" });
    expect(waited(1).text).toBe("One order came while your shop was closed, or just before. Please answer it by 30 Dec 2026, 10:30.");
    const rest = { template: "seller.rest_day", params: { ...shop, day: "2027-01-07", name_en: "Christmas", name_am: "ገና" } };
    expect(describeNotification(en, "en", rest)).toEqual({ text: "7 Jan 2027 is a day of rest for everybody: Christmas. Your shop counts as closed on it. Are you open? Say so with one press on the page of your hours.", href: "/en/seller/s-1/hours" });
    expect(describeNotification(am, "am", rest).text).toContain("ገና");
    for (const template of ["order.ready_for_collection", "order.pick_up_waits", "order.pick_up_last_days"]) {
      const said = describeNotification(en, "en", { template, params: { order_id: "o-1", order_code: "MX-ABC123", last_day: "2027-01-12", part_of_shop: "Alpha" } }).text;
      expect(said).toContain("It is kept until 12 Jan 2027. ");
      expect(said).toContain("Alpha");
      expect(describeNotification(en, "en", { template, params: { order_id: "o-1", order_code: "MX-ABC123", last_day: "2027-01-12" } }).text).toContain("It is kept until 12 Jan 2027.");
    }
    // Sent on a day of rest: it says until when the shop is closed (D-186).
    const closed = { template: "order.pick_up_waits", params: { order_id: "o-1", order_code: "MX-ABC123", last_day: "2027-01-12", closed_until: "2027-01-08T08:00:00+03:00" } };
    expect(describeNotification(en, "en", closed).text).toBe("Order MX-ABC123 is packed and waits for you at the shop. The shop is closed until 8 Jan 2027, 08:00. It is kept until 12 Jan 2027.");
    expect(describeNotification(am, "am", closed).text).toContain("ድረስ ዝግ ነው።");
    // Or while it takes a break, with the day on which it is back where the shop has said one (D-187).
    const away = (away_back_on: string) => ({ template: "order.pick_up_waits", params: { order_id: "o-1", order_code: "MX-ABC123", last_day: "2027-01-12", away_back_on } });
    expect(describeNotification(en, "en", away("2027-01-10")).text).toBe("Order MX-ABC123 is packed and waits for you at the shop. The shop is taking a break. It is back on 10 Jan 2027. Call it before you go there. It is kept until 12 Jan 2027.");
    expect(describeNotification(en, "en", away("")).text).toContain("The shop is taking a break. Call it before you go there. It is kept");
    expect(describeNotification(am, "am", away("")).text).toContain("ሱቁ ለጊዜው ዝግ ነው።");
    // Read later, once it is open or back again, the message says no more that it is not (D-192).
    expect(describeNotification(en, "en", closed, new Date("2027-01-08T08:00:00+03:00")).text).toBe("Order MX-ABC123 is packed and waits for you at the shop. It is kept until 12 Jan 2027.");
    expect(describeNotification(en, "en", away("2027-01-10"), new Date("2027-01-09T23:59:00+03:00")).text).toContain("It is back on 10 Jan 2027");
    expect(describeNotification(en, "en", away("2027-01-10"), new Date("2027-01-10T00:00:00+03:00")).text).toBe("Order MX-ABC123 is packed and waits for you at the shop. It is kept until 12 Jan 2027.");
  });
  it("have words for every template in both languages", () => {
    for (const template of TEMPLATES) {
      for (const t of [en, am]) {
        expect(describeNotification(t, "en", { template, params: {} }).text, template).not.toBe(t.notifications.unknown);
      }
    }
  });
  it("fill in the order code and lead to the right page", () => {
    const buyer = describeNotification(en, "en", { template: "order.placed", params: { order_id: "o-1", seller_order_id: "s-1", order_code: "MX-ABC123" } });
    expect(buyer).toEqual({ text: "Order MX-ABC123 is placed. The shop will answer soon.", href: "/en/orders/o-1" });
    const shop = describeNotification(en, "am", { template: "order.placed_for_seller", params: { seller_id: "x", seller_order_id: "s-1", order_code: "MX-ABC123" } });
    expect(shop.href).toBe("/am/seller/x/orders/s-1");
    expect(describeNotification(en, "en", { template: "review.seller_replied", params: {} }).href).toBe("/en/reviews");
  });
  it("say of an order that was sent to a closed shop when it opens, and why a shop is away (D-171)", () => {
    const params = { order_id: "o-1", order_code: "MX-ABC123", opens_at: "2031-01-06T05:30:00+00:00" };
    expect(describeNotification(en, "en", { template: "order.placed", params: { ...params, one_shop: true } }).text).toBe("Order MX-ABC123 is placed. The shop is closed now. It opens on Monday, 6 January at 8:30 and answers then.");
    expect(describeNotification(en, "en", { template: "order.placed", params: { ...params, one_shop: false } }).text).toContain("Not every shop is open now");
    expect(describeNotification(am, "am", { template: "order.placed", params: { ...params, one_shop: true } }).text).toContain("ጥዋት 2:30");
    const away = describeNotification(en, "en", { template: "seller.away_unanswered", params: { seller_id: "x", count: 3 } });
    expect(away.text).toContain("Your last 3 orders");
    expect(away.href).toBe("/en/seller/x/hours");
    expect(describeNotification(am, "am", { template: "seller.back_open", params: { seller_id: "x" } }).href).toBe("/am/seller/x/hours");
  });
  it("count a shop's hidden products and lead to where one press confirms them (D-139)", () => {
    const params = { seller_id: "x", reminder_id: "r-1", hidden: 2, soon: 3, first_day: "2027-03-15", limit_days: 14 };
    const said = describeNotification(en, "en", { template: "seller.prices_hidden_and_ending", params });
    expect(said.href).toBe("/en/seller/x/offers");
    expect(said.text).toContain("Buyers can no longer order 2 of your products");
    expect(said.text).toContain("and 3 more from 15 Mar 2027");
    for (const template of ["seller.prices_ending", "seller.prices_hidden", "seller.prices_hidden_and_ending"]) {
      for (const [t, lang] of [[en, "en"], [am, "am"]] as const) expect(describeNotification(t, lang, { template, params }).text).not.toContain("{");
    }
    // The top of the Seller centre says the same.
    expect(pricesText(en, "en", { hidden: 2, soon: 3, first_day: "2027-03-15", limit_days: 14 })).toBe(said.text);
    expect(pricesText(en, "en", { hidden: 0, soon: 3, first_day: "2027-03-15", limit_days: 14 })).toContain("one press keeps them on sale");
    expect(pricesText(en, "en", { hidden: 2, soon: 0, first_day: null, limit_days: 14 })).toContain("one press puts them back on sale");
  });
  it("tell whoever asked for a product the answer, and lead to it (D-140)", () => {
    const params = { request_id: "r-1", words: "Kenwood mixer", note: "The red one." };
    expect(describeNotification(en, "en", { template: "request.added", params: { ...params, product_slug: "kenwood-mixer" } })).toEqual({ text: `${BRAND} has what you asked for: “Kenwood mixer”. Open it here. The red one.`, href: "/en/p/kenwood-mixer" });
    expect(describeNotification(am, "am", { template: "request.not_yet", params: { ...params, note: null } })).toEqual({ text: `«Kenwood mixer» ጠይቀው ነበር። ${BRAND_AM} ላይ ገና የለም።`, href: null });
  });
  it(`say from which day ${BRAND}'s rules hold, and lead to that version (D-155)`, () => {
    const params = { version: 3, holds_from: "2027-03-15" };
    const said = describeNotification(en, "en", { template: "rules.buyers", params });
    expect(said).toEqual({ text: `${BRAND} has published version 3 of its terms for buyers. It holds from 15 Mar 2027. Tap to read it. There is nothing you need to do.`, href: "/en/rules/buyers?version=3" });
    const other = describeNotification(am, "am", { template: "rules.privacy", params });
    expect(other.href).toBe("/am/rules/privacy?version=3");
    expect(other.text).not.toMatch(/[{}]/);
  });
  it("lead an answer about somebody's data to the part of the account where it is read (D-134)", () => {
    const answered = { template: "account.data_request_answered", params: { request_id: "r-1" } };
    expect(describeNotification(en, "en", answered).href).toBe("/en/account?show=help#privacy");
    expect(describeNotification(en, "en", { template: "order.talk_for_seller", params: { seller_id: "x", seller_order_id: "s-1", order_code: "MX-ABC123" } }).href).toBe("/en/seller/x/orders/s-1");
  });
  it("lead a buyer's digital item messages to the order page (D-115)", () => {
    const params = { order_id: "o-1", seller_order_id: "s-1", order_code: "MX-ABC123" };
    expect(describeNotification(en, "en", { template: "order.digital_released", params })).toEqual({
      text: "Your digital item for order MX-ABC123 is ready on your order page.",
      href: "/en/orders/o-1",
    });
    expect(describeNotification(am, "am", { template: "order.digital_confirmed", params }).href).toBe("/am/orders/o-1");
  });
  it("lead a shop's bill messages to the bill (D-116)", () => {
    const params = { seller_id: "x", bill_id: "b-1", month: "2026-11-01" };
    expect(describeNotification(en, "en", { template: "bill.sent", params })).toEqual({
      text: `Your monthly ${BRAND} fee bill is ready. Open it to see whether there is something to pay, and how.`,
      href: "/en/seller/x/bills/b-1",
    });
    expect(describeNotification(am, "am", { template: "bill.paused", params }).href).toBe("/am/seller/x/bills/b-1");
  });
  it("lead a message about signing in to the part of the account where it is put right (D-124)", () => {
    const leads = (template: string, lang: "en" | "am" = "en") => describeNotification(en, lang, { template, params: {} }).href;
    for (const template of TEMPLATES.filter((one) => one.startsWith("auth."))) expect(leads(template), template).toMatch(/^\/en\/account\?show=security(#security)?$/);
    // A sign-in the person does not know: straight to "Sign out on every device".
    expect(leads("auth.new_sign_in", "am")).toBe("/am/account?show=security#security");
    expect(leads("auth.password_changed")).toBe("/en/account?show=security");
  });
  it("lead whoever made an invitation to where they confirm it (D-127)", () => {
    const leads = (template: string, params = {}) => describeNotification(en, "en", { template, params }).href;
    expect(leads("seller.invitation_accepted", { seller_id: "x" })).toBe("/en/seller/x/team");
    expect(leads("staff.invitation_accepted")).toBe("/en/admin/staff");
    expect(leads("staff.invitation_confirmed")).toBe("/en/admin");
    // The person who accepted: into the shop once they are in, nowhere before.
    expect(leads("seller.member_added", { seller_id: "x" })).toBe("/en/seller/x");
    expect(leads("invitation.not_confirmed")).toBeNull();
  });
  it("blame nobody for an order that ran out of time: the shop, the rider or the buyer may have been late (D-124)", () => {
    for (const template of ["order.cancelled_not_fulfilled", "order.cancelled_not_fulfilled_for_seller"]) {
      expect(describeNotification(en, "en", { template, params: { order_code: "MX-ABC123" } }).text).toMatch(/^Order MX-ABC123 was cancelled because it was not completed in time\./);
      expect(describeNotification(am, "am", { template, params: { order_code: "MX-ABC123" } }).text).not.toMatch(/ሱቁ|ገዢው/);
    }
    // The buyer is asked as well, and still nobody is blamed (D-134).
    const of = (template: string) => describeNotification(en, "en", { template, params: { order_code: "MX-ABC123" } }).text;
    expect(of("order.cancelled_not_fulfilled")).toBe("Order MX-ABC123 was cancelled because it was not completed in time. Did you get it all the same? Please say yes or no.");
    expect(of("order.cancelled_not_fulfilled_for_seller")).toBe("Order MX-ABC123 was cancelled because it was not completed in time.");
  });
  it("never show a template code the app does not know", () => {
    expect(describeNotification(en, "en", { template: "something.new", params: {} })).toEqual({ text: en.notifications.unknown, href: null });
    // To MarkX's own staff (D-146): a number, and the way to the staff area.
    expect(describeNotification(en, "en", { template: "staff.news", params: { notice_id: "n-1", count: 2 } })).toEqual({ text: `New for ${BRAND} staff: 2. Open the staff area to see it.`, href: "/en/admin" });
    expect(describeNotification(am, "am", { template: "staff.waiting", params: { notice_id: "n-1", count: 3 } })).toEqual({ text: expect.stringContaining("3"), href: "/am/admin" });
  });
});
