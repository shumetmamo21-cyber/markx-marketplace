"""News of an order by email, for whoever no message in Telegram reaches (D-166): which news,
and its words.

An email says what the message in Telegram says (`texts.render_telegram`), in the person's own
language, under a subject of its own and with one button that leads to the order. The two that
speak of the buttons under a message in Telegram have the words of `texts.ORDER_TEXTS`.

Never in an email: the code for the door, the buyer's name, number or place, or the key of a
digital product. None of them is asked for here, and `texts` fills in the order's code and
fixed days alone; a shop's message also names the products, as in Telegram (F-26).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from markx.core.brand import named
from markx.notifications import application_texts, question_texts, shop_texts, texts

TOPIC = "email.order_news"

NEW_ORDER = "order.placed_for_seller"

# template -> {language -> subject}. To the shop's people who may answer orders, then to the
# buyer. PROVISIONAL (P-166-5): the counterparts of a digital order, and a new message about
# an order whose problem is looked at, are among them.
SUBJECTS: dict[str, dict[str, str]] = named(
    {
        NEW_ORDER: {
            "en": "New order {code}: please answer",
            "am": "አዲስ ትዕዛዝ {code}፦ እባክዎ መልስ ይስጡ",
        },
        "order.approaching_response_deadline": {
            "en": "Order {code} still waits for your answer",
            "am": "ትዕዛዝ {code} አሁንም መልስዎን ይጠብቃል",
        },
        # An order that ran out, or that MarkX cancelled, and what comes before it (D-184).
        "order.expired_unanswered": {
            "en": "Order {code} ended: it was not answered in time",
            "am": "ትዕዛዝ {code} አብቅቷል፦ በጊዜው መልስ አልተሰጠውም",
        },
        "order.cancelled_not_fulfilled_for_seller": {
            "en": "[[brand]] cancelled order {code}: it was not completed in time",
            "am": "[[brand:am]] ትዕዛዝ {code}ን ሰርዟል፦ በጊዜው አልተጠናቀቀም",
        },
        "order.not_sent_in_time_for_seller": {
            "en": "Order {code} is late: please send it",
            "am": "ትዕዛዝ {code} ዘግይቷል፦ እባክዎ ይላኩት",
        },
        "order.pick_up_last_days_for_seller": {
            "en": "Order {code} has not been picked up yet",
            "am": "ትዕዛዝ {code} ገና አልተወሰደም",
        },
        "order.cancelled_by_buyer": {
            "en": "The buyer cancelled order {code}",
            "am": "ገዢው ትዕዛዝ {code}ን ሰርዘዋል",
        },
        "order.problem_reported_for_seller": {
            "en": "A problem with order {code}",
            "am": "በትዕዛዝ {code} ላይ ችግር",
        },
        "order.digital_problem_for_seller": {
            "en": "A problem with order {code}",
            "am": "በትዕዛዝ {code} ላይ ችግር",
        },
        "order.digital_paid_for_seller": {
            "en": "The buyer of order {code} says they have paid",
            "am": "የትዕዛዝ {code} ገዢ ከፍያለሁ ብለዋል",
        },
        "order.problem_buyer_added": {
            "en": "The buyer wrote about the problem with order {code}",
            "am": "ገዢው ስለ ትዕዛዝ {code} ችግር ተጨማሪ ጽፈዋል",
        },
        "order.problem_reminder_for_seller": {
            "en": "Order {code}: the buyer still waits for your answer",
            "am": "ትዕዛዝ {code}፦ ገዢው አሁንም መልስዎን ይጠብቃሉ",
        },
        "order.problem_agreed_for_seller": {
            "en": "The buyer said yes about order {code}",
            "am": "ገዢው ስለ ትዕዛዝ {code} ተስማምተዋል",
        },
        "dispute.decided_for_seller": {
            "en": "[[brand]] decided about order {code}",
            "am": "[[brand:am]] ስለ ትዕዛዝ {code} ወስኗል",
        },
        "order.refunded_for_seller": {
            "en": "Order {code}: the buyer has the money back",
            "am": "ትዕዛዝ {code}፦ ለገዢው ገንዘቡ ተመልሷል",
        },
        "order.problem_with_staff_for_seller": {
            "en": "[[brand]] staff decide about order {code}",
            "am": "ስለ ትዕዛዝ {code} የ[[brand:am]] ሰራተኞች ይወስናሉ",
        },
        "order.problem_not_there_for_seller": {
            "en": "Order {code}: the buyer says it is not there yet",
            "am": "ትዕዛዝ {code}፦ ገዢው ገና አልደረሰኝም ብለዋል",
        },
        "order.problem_settled_for_seller": {
            "en": "The problem with order {code} is settled",
            "am": "የትዕዛዝ {code} ችግር ተፈትቷል",
        },
        "order.problem_decided_for_seller": {
            "en": "The decision about order {code}: something to do",
            "am": "ስለ ትዕዛዝ {code} የተሰጠ ውሳኔ፦ የሚያደርጉት አለ",
        },
        "order.confirmed_by_phone_for_seller": {
            "en": "Order {code} counts as handed over: the buyer confirmed it by phone",
            "am": "ገዢው ትዕዛዝ {code}ን እንደተረከቡ ይቆጠራል፦ በስልክ አረጋግጠዋል",
        },
        "order.talk_for_seller": {
            "en": "A new message about order {code}",
            "am": "ስለ ትዕዛዝ {code} አዲስ መልዕክት",
        },
        "order.rider_handed_over_for_seller": {
            "en": "The rider handed over order {code}",
            "am": "ሞተረኛው ትዕዛዝ {code}ን አስረክቧል",
        },
        "order.rider_did_not_deliver_for_seller": {
            "en": "The rider could not hand over order {code}",
            "am": "ሞተረኛው ትዕዛዝ {code}ን ማስረከብ አልቻለም",
        },
        # -- to the buyer
        "order.placed": {
            "en": "Your order {code} was sent to the shop",
            "am": "ትዕዛዝዎ {code} ወደ ሱቁ ተልኳል",
        },
        "order.seller_confirmed": {
            "en": "The shop accepted order {code}",
            "am": "ሱቁ ትዕዛዝ {code}ን ተቀብሏል",
        },
        "order.digital_confirmed": {
            "en": "Order {code}: now pay the shop",
            "am": "ትዕዛዝ {code}፦ አሁን ለሱቁ ይክፈሉ",
        },
        "order.seller_declined": {
            "en": "The shop could not fill order {code}",
            "am": "ሱቁ ትዕዛዝ {code}ን ማሟላት አልቻለም",
        },
        "order.seller_did_not_answer": {
            "en": "The shop did not answer order {code}",
            "am": "ሱቁ ለትዕዛዝ {code} መልስ አልሰጠም",
        },
        "order.ready_for_collection": {
            "en": "Order {code} is ready to collect",
            "am": "ትዕዛዝ {code} ለመውሰድ ዝግጁ ነው",
        },
        "order.pick_up_waits": {
            "en": "Order {code} waits for you at the shop",
            "am": "ትዕዛዝ {code} በሱቁ ይጠብቅዎታል",
        },
        "order.pick_up_last_days": {
            "en": "Order {code}: the last days to pick it up",
            "am": "ትዕዛዝ {code}፦ ለመውሰድ የቀሩት የመጨረሻ ቀናት",
        },
        "order.not_sent_in_time": {
            "en": "Order {code} is late",
            "am": "ትዕዛዝ {code} ዘግይቷል",
        },
        "order.out_for_delivery": {
            "en": "Order {code} is on the way",
            "am": "ትዕዛዝ {code} በመንገድ ላይ ነው",
        },
        "order.sent_by_transport": {
            "en": "Order {code} is on its way to you by bus or another transport",
            "am": "ትዕዛዝ {code} በአውቶቡስ ወይም በሌላ ትራንስፖርት በመምጣት ላይ ነው",
        },
        "order.sent_to_another_town": {
            "en": "Order {code} is on its way to your town",
            "am": "ትዕዛዝ {code} ወደ ከተማዎ በመምጣት ላይ ነው",
        },
        "order.delivery_failed": {
            "en": "The delivery of order {code} did not succeed",
            "am": "የትዕዛዝ {code} ማድረስ አልተሳካም",
        },
        "order.delivery_failed_by_rider": {
            "en": "The delivery of order {code} did not succeed",
            "am": "የትዕዛዝ {code} ማድረስ አልተሳካም",
        },
        "order.returned": {
            "en": "Order {code} went back to the shop",
            "am": "ትዕዛዝ {code} ወደ ሱቁ ተመልሷል",
        },
        "order.did_you_get_it": {
            "en": "Did you get order {code}?",
            "am": "ትዕዛዝ {code} ደርሶዎታል?",
        },
        "order.cancelled_not_fulfilled": {
            "en": "Order {code} was cancelled. Did you get it?",
            "am": "ትዕዛዝ {code} ተሰርዟል። ደርሶዎታል?",
        },
        texts.DIGITAL_KEY_TEMPLATE: {
            "en": "Your digital item for order {code} is ready",
            "am": "የትዕዛዝ {code} ዲጂታል ዕቃዎ ዝግጁ ነው",
        },
        "order.digital_not_received": {
            "en": "The shop has not received your payment for order {code}",
            "am": "የትዕዛዝ {code} ክፍያዎ ለሱቁ አልደረሰም",
        },
        "order.digital_ended_nobody_paid": {
            "en": "Order {code} has ended",
            "am": "ትዕዛዝ {code} አብቅቷል",
        },
        "order.digital_ended_unpaid": {
            "en": "The shop ended order {code}",
            "am": "ሱቁ ትዕዛዝ {code}ን ዘግቷል",
        },
        "order.problem_seller_replied": {
            "en": "The shop answered about order {code}",
            "am": "ሱቁ ስለ ትዕዛዝ {code} መልስ ሰጥቷል",
        },
        "order.problem_offer": {
            "en": "Order {code}: the shop offers something. Yes or no?",
            "am": "ትዕዛዝ {code}፦ ሱቁ የሚያቀርበው አለ። አዎ ወይስ አይ?",
        },
        "order.problem_offer_again": {
            "en": "Order {code}: please say yes or no",
            "am": "ትዕዛዝ {code}፦ እባክዎ «አዎ» ወይም «አይ» ይበሉ",
        },
        "order.problem_not_agreed": {
            "en": "Order {code}: the shop does not agree, [[brand]] decides",
            "am": "ትዕዛዝ {code}፦ ሱቁ አልተስማማም፤ [[brand:am]] ይወስናል",
        },
        "order.problem_with_staff": {
            "en": "[[brand]] staff decide about order {code}",
            "am": "ስለ ትዕዛዝ {code} የ[[brand:am]] ሰራተኞች ይወስናሉ",
        },
        "order.problem_is_it_there": {
            "en": "Order {code}: is it there?",
            "am": "ትዕዛዝ {code}፦ ደርሶዎታል?",
        },
        "order.problem_is_it_there_again": {
            "en": "Order {code}: is it there? Please answer until tomorrow",
            "am": "ትዕዛዝ {code}፦ ደርሶዎታል? እባክዎ እስከ ነገ መልስ ይስጡ",
        },
        "order.problem_settled": {
            "en": "The problem with order {code} is settled",
            "am": "የትዕዛዝ {code} ችግር ተፈትቷል",
        },
        "order.problem_decided": {
            "en": "The decision about order {code}",
            "am": "ስለ ትዕዛዝ {code} የተሰጠ ውሳኔ",
        },
        "order.talk": {
            "en": "A new message about order {code}",
            "am": "ስለ ትዕዛዝ {code} አዲስ መልዕክት",
        },
        "dispute.decided": {
            "en": "The decision about order {code}",
            "am": "ስለ ትዕዛዝ {code} የተሰጠ ውሳኔ",
        },
        "order.refunded": {
            "en": "The decision about order {code}",
            "am": "ስለ ትዕዛዝ {code} የተሰጠ ውሳኔ",
        },
        "order.confirmed_by_phone": {
            "en": "Order {code} counts as handed over to you",
            "am": "ትዕዛዝ {code} እንደተረከቡት ይቆጠራል",
        },
        "order.decided_delivered": {
            "en": "The decision about order {code}",
            "am": "ስለ ትዕዛዝ {code} የተሰጠ ውሳኔ",
        },
        "order.decided_not_delivered": {
            "en": "The decision about order {code}",
            "am": "ስለ ትዕዛዝ {code} የተሰጠ ውሳኔ",
        },
        "order.ended_by_staff": {
            "en": "Order {code} was ended",
            "am": "ትዕዛዝ {code} ተዘግቷል",
        },
    }
)
TEMPLATES = frozenset(SUBJECTS)

# MarkX's bill to a shop (D-116) goes the same way (D-170, PROVISIONAL P-170-2): a shop that no
# message in Telegram reaches would find its new orders paused without a word before it.
BILL_SUBJECTS: dict[str, dict[str, str]] = named(
    {
        "bill.sent": {
            "en": "Your [[brand]] bill for the month is ready",
            "am": "የወሩ የ[[brand:am]] የሂሳብ መጠየቂያዎ ዝግጁ ነው",
        },
        "bill.overdue": {
            "en": "Your [[brand]] bill is due today",
            "am": "የ[[brand:am]] የሂሳብ መጠየቂያዎ የመክፈያ ቀን ዛሬ ነው",
        },
        "bill.paused": {
            "en": "Your shop's new orders are paused: a bill is unpaid",
            "am": "የሱቅዎ አዳዲስ ትዕዛዞች ቆመዋል፦ ያልተከፈለ የሂሳብ መጠየቂያ አለ",
        },
        "bill.paid": {
            "en": "Your payment to [[brand]] is recorded",
            "am": "ለ[[brand:am]] የከፈሉት ተመዝግቧል",
        },
        # D-175: each step of a payment.
        "bill.covered": {
            "en": "Your [[brand]] bill for the month: nothing to pay",
            "am": "የወሩ የ[[brand:am]] የሂሳብ መጠየቂያዎ፦ የሚከፈል የለም",
        },
        "bill.part": {
            "en": "Your payment is recorded: a part of the [[brand]] bill is left",
            "am": "ክፍያዎ ተመዝግቧል፦ ከ[[brand:am]] የሂሳብ መጠየቂያ ቀሪ አለ",
        },
        "bill.nothing": {
            "en": "No money came for your [[brand]] bill",
            "am": "ለ[[brand:am]] የሂሳብ መጠየቂያዎ ምንም ገንዘብ አልደረሰም",
        },
        # D-187
        "bill.paused_nothing_came": {
            "en": "Your shop's new orders are paused: no money came for a bill",
            "am": "የሱቅዎ አዳዲስ ትዕዛዞች ቆመዋል፦ ለሂሳብ መጠየቂያ ገንዘብ አልደረሰም",
        },
        "bill.overdue_nothing_came": {
            "en": "Your [[brand]] bill is due today: no money came for it",
            "am": "የ[[brand:am]] የሂሳብ መጠየቂያዎ የመክፈያ ቀን ዛሬ ነው፦ ገንዘብ አልደረሰም",
        },
        "bill.overdue_closed": {
            "en": "Your closed shop's [[brand]] bill is due today",
            "am": "የተዘጋው ሱቅዎ የ[[brand:am]] የሂሳብ መጠየቂያ የመክፈያ ቀን ዛሬ ነው",
        },
        "bill.unpaid_closed": {
            "en": "Your closed shop still has [[a brand]] bill to pay",
            "am": "የተዘጋው ሱቅዎ ገና የሚከፈል የ[[brand:am]] የሂሳብ መጠየቂያ አለው",
        },
        "bill.paid_open_again": {
            "en": "Your payment is recorded, and your shop takes new orders again",
            "am": "የከፈሉት ተመዝግቧል፤ ሱቅዎም እንደገና አዳዲስ ትዕዛዞችን ይቀበላል",
        },
        "bill.part_open_again": {
            "en": "Your payment is recorded: a part is left. Your shop takes new orders again",
            "am": "የከፈሉት ተመዝግቧል፦ ቀሪ አለ፤ ሱቅዎም እንደገና አዳዲስ ትዕዛዞችን ይቀበላል",
        },
        # D-189
        "bill.part_still_stopped": {
            "en": "Your payment is recorded: a part is left, and new orders stay stopped",
            "am": "የከፈሉት ተመዝግቧል፦ ቀሪ አለ፤ አዳዲስ ትዕዛዞችም እንደቆሙ ናቸው",
        },
        "bill.part_another_stops": {
            "en": "Your payment is recorded: a part is left, and another bill is unpaid",
            "am": "የከፈሉት ተመዝግቧል፦ ቀሪ አለ፤ ያልተከፈለ ሌላ የሂሳብ መጠየቂያም አለ",
        },
        "bill.more_time": {
            "en": "You have more time for [[a brand]] bill",
            "am": "ለአንድ የ[[brand:am]] የሂሳብ መጠየቂያ ተጨማሪ ጊዜ አለዎት",
        },
        "bill.more_time_open_again": {
            "en": "You have more time for [[a brand]] bill, and your shop takes new orders again",
            "am": "ለአንድ የ[[brand:am]] የሂሳብ መጠየቂያ ተጨማሪ ጊዜ አለዎት፤ ሱቅዎም እንደገና አዳዲስ ትዕዛዞችን ይቀበላል",
        },
        "bill.more_time_still_stopped": {
            "en": "You have more time for [[a brand]] bill; another one is still unpaid",
            "am": "ለአንድ የ[[brand:am]] የሂሳብ መጠየቂያ ተጨማሪ ጊዜ አለዎት፤ ሌላው ግን ገና አልተከፈለም",
        },
        "bill.resumed": {
            "en": "Your shop takes new orders again",
            "am": "ሱቅዎ እንደገና አዳዲስ ትዕዛዞችን ይቀበላል",
        },
    }
)
BILLS = frozenset(BILL_SUBJECTS)

# What the link of an order without an account was used for (D-204).
LEAVING_SUBJECTS: dict[str, dict[str, str]] = {
    "order.deletion_asked": {
        "en": "Your name and number will be deleted from order {code}",
        "am": "ስምዎና ቁጥርዎ ከትዕዛዝ {code} ይሰረዛሉ",
    },
}

# A shop that is away because orders passed without an answer, and one that is back (D-171): for
# a shop that only an address reaches too. Their words in Telegram speak of its buttons.
ABSENCE_SUBJECTS: dict[str, dict[str, str]] = {
    "seller.away_unanswered": {
        "en": "Your shop is away: orders passed without an answer",
        "am": "ሱቅዎ ለጊዜው ዝግ ነው፦ ትዕዛዞች ያለ መልስ አልፈዋል",
    },
    "seller.back_open": {
        "en": "Your shop takes orders again",
        "am": "ሱቅዎ እንደገና ትዕዛዝ ይቀበላል",
    },
}
ABSENCE_WORDS: dict[str, dict[str, str]] = named(
    {
        "seller.away_unanswered": {
            "en": "Your last {count} orders passed without an answer, so [[brand]] has your shop as away "
            "now. Buyers see your goods and cannot order them. Are you there? Open the page and press "
            "“We are back”: they can order again at once. Was it a day of rest? Say your hours there, "
            "and no order passes while you are closed.",
            "am": (
                "የመጨረሻዎቹ {count} ትዕዛዞችዎ ያለ መልስ አልፈዋል፤ ስለዚህ [[brand:am]] አሁን ሱቅዎን ለጊዜው ዝግ አድርጎ መዝግቧል። ገዢዎች "
                "ዕቃዎችዎን ያያሉ፣ ማዘዝ ግን አይችሉም። አሉ? ገጹን ከፍተው «ተመልሰናል»ን ይጫኑ፦ ገዢዎች ወዲያውኑ እንደገና ማዘዝ ይችላሉ። "
                "የእረፍት ቀን ነበር? የሥራ ሰዓትዎን እዚያው ያስገቡ፤ ሱቅዎ ዝግ ሲሆን ምንም ትዕዛዝ አያልፍም።"
            ),
        },
        "seller.back_open": {
            "en": "Welcome back. Your shop takes orders again. Are your prices and stock still right? "
            "Open the page and confirm them with one press.",
            "am": (
                "እንኳን ደህና ተመለሱ። ሱቅዎ እንደገና ትዕዛዝ ይቀበላል። ዋጋዎችዎና የዕቃ ብዛቶችዎ አሁንም ትክክል ናቸው? ገጹን ከፍተው በአንድ "
                "መንካት ያረጋግጧቸው።"
            ),
        },
    }
)
ABSENCE = frozenset(ABSENCE_SUBJECTS)
# Questions to a shop, and what becomes of them (D-172).
QUESTIONS = question_texts.TEMPLATES
# The shop's days: what came while it was closed, a day of rest, its week (D-184).
SHOP_DAYS = shop_texts.TEMPLATES
# What was decided about an application (D-207).
APPLICATIONS = application_texts.TEMPLATES
BY_EMAIL = TEMPLATES | BILLS | ABSENCE | QUESTIONS | SHOP_DAYS | APPLICATIONS

# Their words in Telegram speak of the buttons under the message there.
_NOT_TELEGRAMS_WORDS = frozenset({NEW_ORDER, "order.approaching_response_deadline"})
# How a message begins that has no header above it.
_BEGINS = named({"en": "[[brand]]: ", "am": "[[brand:am]]፦ "})
OPEN_ORDER = {"en": "Open the order", "am": "ትዕዛዙን ክፈት"}
OPEN_HOURS = {"en": "Open the page of your shop", "am": "የሱቅዎን ገጽ ክፈት"}
OPEN_BILL = {"en": "Open the bill", "am": "የሂሳብ መጠየቂያውን ክፈት"}
WHY_BY_EMAIL = named(
    {
        "en": "[[brand]] could not tell you this in Telegram, so it came by email.",
        "am": "[[brand:am]] ይህን በቴሌግራም ሊነግርዎ ስላልቻለ በኢሜይል ልኮታል።",
    }
)
# A shop's new order goes there in any case (D-203).
WHY_EVERY_WAY = named(
    {
        "en": "A new order comes in every way in which [[brand]] reaches you.",
        "am": "አዲስ ትዕዛዝ [[brand:am]] እርስዎን በሚያገኝባቸው መንገዶች ሁሉ ይመጣል።",
    }
)
CONNECT = {
    "en": "To hear of your orders in Telegram, connect it in your account.",
    "am": "ስለ ትዕዛዞችዎ በቴሌግራም እንዲነገርዎ በመለያዎ ውስጥ ቴሌግራምን ያገናኙ።",
}


def why(template: str) -> dict[str, str]:
    return WHY_EVERY_WAY if template == NEW_ORDER else WHY_BY_EMAIL


def subject(template: str, code: str, language: str) -> str:
    if template in BILLS:
        return BILL_SUBJECTS[template][language]
    if template in ABSENCE:
        return ABSENCE_SUBJECTS[template][language]
    if template in QUESTIONS:
        return question_texts.SUBJECTS[template][language]
    if template in SHOP_DAYS:
        return shop_texts.SUBJECTS[template][language]
    if template in APPLICATIONS:
        return application_texts.SUBJECTS[template][language]
    if template in LEAVING_SUBJECTS:
        return LEAVING_SUBJECTS[template][language].replace("{code}", code)
    return SUBJECTS[template][language].replace("{code}", code)


# D-200: an email that asks for a bill says where to pay it, a line for each way, as the bill does.
# Added when it is sent, so it is what the setting says then.
WHERE_TO_PAY = "where_to_pay"
ASKS_FOR_THE_BILL = frozenset(
    {
        "bill.sent", "bill.overdue", "bill.overdue_nothing_came", "bill.overdue_closed",
        "bill.paused", "bill.paused_nothing_came", "bill.unpaid_closed", "bill.nothing",
        "bill.more_time", "bill.more_time_open_again", "bill.more_time_still_stopped",
        "bill.part", "bill.part_open_again", "bill.part_still_stopped", "bill.part_another_stops",
    }
)  # fmt: skip
_PAY_HERE = {"en": "Pay here:", "am": "እዚህ ይክፈሉ፦"}


def lines(template: str, params: Mapping[str, Any], language: str) -> tuple[str, ...]:
    """What the email says, a paragraph for each line."""
    said = _lines(template, params, language)
    where = params.get(WHERE_TO_PAY)
    if template not in ASKS_FOR_THE_BILL or not isinstance(where, str):
        return said
    return (*said, _PAY_HERE[language], *where.split("\n"))


def _lines(template: str, params: Mapping[str, Any], language: str) -> tuple[str, ...]:
    """What the message in Telegram says, a paragraph for each of its lines."""
    if template in ABSENCE:
        shop = texts.SHOP_LINE[language].replace("{shop}", str(params[texts.SHOP_PARAM]))
        words = ABSENCE_WORDS[template][language]
        return (shop, words.replace("{count}", str(int(params.get("count") or 0))))
    if template in QUESTIONS:
        try:
            return question_texts.lines(template, params, language, by_email=True)
        except question_texts.Missing:
            raise texts.UnsafeText("the question is gone") from None
    if template in SHOP_DAYS:
        try:
            return shop_texts.lines(template, params, language, by_email=True)
        except shop_texts.Missing as exc:
            raise texts.UnsafeText(f"text for {template!r} needs {exc}") from None
    if template in APPLICATIONS:
        return (application_texts.WORDS[template][language],)
    said = (
        texts.render(template, params, language)
        if template in _NOT_TELEGRAMS_WORDS
        else texts.render_telegram(template, params, language)
    )
    said = said.removeprefix(_BEGINS[language])
    first, *more = (said[:1].upper() + said[1:]).split("\n")
    also = (texts.PRODUCTS_PARAM, texts.PART_PARAM, texts.CALL_FIRST_PARAM, "answer_until")
    if any(params.get(one) for one in also) and template in _NOT_TELEGRAMS_WORDS:
        # The products and the shop, as `render_telegram` writes and checks them.
        more = texts.render_telegram(template, params, language).split("\n")[1:]
    return (first, *more)
