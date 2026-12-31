"""The short texts that leave the server by SMS or Telegram (D-092).

A notification is stored as a template name and parameters. The web app has
its own words for every template (`apps/web/messages/*.json`); a message that
leaves the server needs words here, in both languages.

The rule that matters: **the only parameter an SMS may carry is the order
code.** (Telegram: also the weekly message's figures, the shop's public name on a message
about its prices, D-145, on a store's own
order messages the product names, F-26, and on a buyer's own release message
of a digital order its licence key, D-115; see `render_telegram`.) Never a buyer's or seller's name, phone number, address,
handover code, price or product: an SMS sits unencrypted on a phone and at
the provider, and a Telegram message on Telegram's servers. The person opens
MarkX, signed in, to see the rest. `render` refuses any other placeholder,
and a test checks every text.

Each text fits in at most two SMS segments (Amharic is always UCS-2, 67
units a part), so one alert costs at most two messages. A unit test checks
that too.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from markx.core.codes import is_order_code
from markx.core.ethiopian import date_in_words, day_in_words, moment_in_words
from markx.notifications import question_texts, shop_texts, staff_texts, step_texts

# The parameters a text may use. Nothing else is ever filled in.
ALLOWED_PLACEHOLDERS = frozenset({"code"})
MAX_SEGMENTS_PER_TEXT = 2

# template -> {language -> text}. Order alerts only: these are the messages
# worth a paid SMS (D-092). The seller's come first.
ORDER_TEXTS: dict[str, dict[str, str]] = {
    # -- to the shop's order handlers ------------------------------------------------
    "order.placed_for_seller": {
        "en": "MarkX: new order {code}. Accept or decline it in your Seller centre before "
        "the deadline.",
        "am": "ማርክኤክስ፦ አዲስ ትዕዛዝ {code}። ጊዜው ሳያልፍ በሻጭ ማዕከልዎ ይቀበሉት ወይም አይቀበሉት።",
    },
    "order.approaching_response_deadline": {
        "en": "MarkX: order {code} is still waiting for your answer and expires soon.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} መልስዎን እየጠበቀ ነው፤ በቅርቡ ጊዜው ያልፋል።",
    },
    "order.expired_unanswered": {
        "en": "MarkX: order {code} expired because it was not answered in time.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} በጊዜው መልስ ስላላገኘ ጊዜው አልፏል።",
    },
    "order.cancelled_by_buyer": {
        "en": "MarkX: the buyer cancelled order {code}.",
        "am": "ማርክኤክስ፦ ገዢው ትዕዛዝ {code}ን ሰርዘዋል።",
    },
    # A digital order's buyer pays the shop directly (D-132).
    "order.digital_paid_for_seller": {
        "en": "MarkX: the buyer of order {code} says they have paid. Look in your telebirr or "
        "bank account first; then record the payment in your Seller centre, or answer that you "
        "have not received it.",
        "am": (
            "ማርክኤክስ፦ የትዕዛዝ {code} ገዢ ከፍያለሁ ብለዋል። መጀመሪያ የቴሌብር ወይም የባንክ ሂሳብዎን ይመልከቱ፤ ከዚያ በሻጭ ማዕከልዎ "
            "ክፍያውን ይመዝግቡ፣ ወይም እንዳልደረሰዎት መልስ ይስጡ።"
        ),
    },
    "order.digital_problem_for_seller": {
        "en": "MarkX: the buyer of order {code} says they have paid and asked MarkX for help. "
        "MarkX staff see this order now. Please check your account and answer in your Seller "
        "centre.",
        "am": (
            "ማርክኤክስ፦ የትዕዛዝ {code} ገዢ ከፍያለሁ ብለው የማርክኤክስን እርዳታ ጠይቀዋል። የማርክኤክስ ሰራተኞች ይህን ትዕዛዝ አሁን "
            "ያዩታል። እባክዎ ሂሳብዎን አይተው በሻጭ ማዕከልዎ መልስ ይስጡ።"
        ),
    },
    "order.problem_reported_for_seller": {
        "en": "MarkX: the buyer reported a problem with order {code}. Open it in your Seller centre: "
        "there you read what is wrong and who acts now.",
        "am": "ማርክኤክስ፦ ገዢው በትዕዛዝ {code} ላይ ችግር አሳውቀዋል። በሻጭ ማዕከልዎ ይክፈቱት፦ ችግሩ ምን እንደሆነና አሁን ማን እርምጃ "
        "እንደሚወስድ እዚያ ያነባሉ።",
    },
    "order.refunded_for_seller": {
        "en": "MarkX decided the problem on order {code}: you refunded the buyer. "
        "Open the order to see whether something is left for you to do.",
        "am": "ማርክኤክስ በትዕዛዝ {code} ችግር ላይ ወስኗል፦ ለገዢው ገንዘብ መልሰዋል። የሚቀርዎት ሥራ እንዳለ ለማየት ትዕዛዙን ይክፈቱ።",
    },
    "dispute.decided_for_seller": {
        "en": "MarkX decided the problem on order {code}. See your Seller centre.",
        "am": "ማርክኤክስ በትዕዛዝ {code} ችግር ላይ ወስኗል። የሻጭ ማዕከልዎን ይመልከቱ።",
    },
    # -- to the buyer --------------------------------------------------------------------
    "order.seller_confirmed": {
        "en": "MarkX: the shop accepted order {code}.",
        "am": "ማርክኤክስ፦ ሱቁ ትዕዛዝ {code}ን ተቀብሏል።",
    },
    "order.seller_declined": {
        "en": "MarkX: the shop could not fill order {code}. Open MarkX for other offers.",
        "am": "ማርክኤክስ፦ ሱቁ ትዕዛዝ {code}ን ማሟላት አልቻለም። ሌሎች አቅርቦቶችን በማርክኤክስ ይመልከቱ።",
    },
    "order.seller_did_not_answer": {
        "en": "MarkX: the shop did not answer order {code} in time. Open MarkX for other offers.",
        "am": "ማርክኤክስ፦ ሱቁ ለትዕዛዝ {code} በጊዜው መልስ አልሰጠም። ሌሎች አቅርቦቶችን በማርክኤክስ ይመልከቱ።",
    },
    "order.ready_for_collection": {
        "en": "MarkX: order {code} is ready to collect at the shop. Bring your handover code "
        "from MarkX.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} በሱቁ ለመውሰድ ዝግጁ ነው። የማስረከቢያ ኮድዎን ከማርክኤክስ ይዘው ይምጡ።",
    },
    "order.out_for_delivery": {
        "en": "MarkX: order {code} is on the way.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} በመንገድ ላይ ነው።",
    },
    # To another town, or by bus (D-180). Telegram and an email say more (`TELEGRAM_TEXTS`).
    "order.sent_by_transport": {
        "en": "MarkX: order {code} is coming by bus or another transport. With whom, the number and "
        "the day are on your order page. Look at it first, then pay.",
        "am": (
            "ማርክኤክስ፦ ትዕዛዝ {code} በአውቶቡስ ወይም በሌላ ትራንስፖርት ይመጣል። በማን፣ የሚደወልበት ቁጥርና ቀኑ በትዕዛዝ ገጽዎ ላይ "
            "አሉ። መጀመሪያ አይተው ከዚያ ይክፈሉ።"
        ),
    },
    "order.sent_to_another_town": {
        "en": "MarkX: order {code} is on its way to your town. Your order page says who brings it, "
        "the number to call and the day.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ወደ ከተማዎ በመምጣት ላይ ነው። ማን እንደሚያመጣው፣ ቁጥሩና ቀኑ በትዕዛዝ ገጽዎ ላይ አሉ።",
    },
    "order.delivered": {
        # True of what a rider brought and of what the buyer picked up (D-187).
        "en": "MarkX: order {code} was handed over to you.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code}ን ተረክበዋል።",
    },
    # A digital order (D-115): the buyer now pays the shop directly, and the
    # shop's recorded payment releases the item.
    "order.digital_confirmed": {
        "en": "MarkX: the shop confirmed order {code}. Pay the shop as your order page shows; "
        "the item is yours as soon as the shop records the payment.",
        "am": "ማርክኤክስ፦ ሱቁ ትዕዛዝ {code}ን አረጋግጧል። በትዕዛዝ ገጽዎ እንደሚታየው ለሱቁ ይክፈሉ፤ "
        "ክፍያው እንደተመዘገበ ዕቃው ይሰጥዎታል።",
    },
    # The buyer said "I have paid" and the shop answered (D-132).
    "order.digital_not_received": {
        "en": "MarkX: the shop says it has not received your payment for order {code}. Open your "
        "order page to check it.",
        "am": "ማርክኤክስ፦ ሱቁ የትዕዛዝ {code} ክፍያዎ እንዳልደረሰው ይገልጻል። የትዕዛዝ ገጽዎን ይክፈቱ።",
    },
    "order.digital_ended_unpaid": {
        "en": "MarkX: the shop ended order {code}, because it did not receive your payment.",
        "am": "ማርክኤክስ፦ ሱቁ ክፍያዎ ስላልደረሰው ትዕዛዝ {code}ን ዘግቷል።",
    },
    "order.digital_released": {
        "en": "MarkX: your digital item for order {code} is ready. Open your order page on "
        "MarkX to get it.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ዲጂታል ዕቃዎ ዝግጁ ነው። ለመውሰድ የትዕዛዝ ገጽዎን ይክፈቱ።",
    },
    "order.completed": {
        "en": "MarkX: order {code} is completed. You can rate your purchase in MarkX.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ተጠናቋል። ግዢዎን በማርክኤክስ መገምገም ይችላሉ።",
    },
    "order.cancelled_not_fulfilled": {
        "en": "MarkX: order {code} was cancelled because it was not completed in time. Did you "
        "get it all the same? Please say yes or no on your order page.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} በጊዜው ስላልተጠናቀቀ ተሰርዟል። ያም ሆኖ ደርሶዎታል? በትዕዛዝ ገጽዎ «አዎ» ወይም «አይ» ይበሉ።",
    },
    "order.problem_reported": {
        "en": "MarkX: your problem report on order {code} was received.",
        "am": "ማርክኤክስ፦ በትዕዛዝ {code} ላይ ያሳወቁት ችግር ደርሶናል።",
    },
    "order.refunded": {
        "en": "MarkX decided the problem on order {code}: the shop refunded you.",
        "am": "ማርክኤክስ በትዕዛዝ {code} ችግር ላይ ወስኗል፦ ሱቁ ገንዘብዎን መልሷል።",
    },
    "dispute.decided": {
        "en": "MarkX decided the problem on order {code}. Open MarkX to see the decision.",
        "am": "ማርክኤክስ በትዕዛዝ {code} ችግር ላይ ወስኗል። ውሳኔውን በማርክኤክስ ይመልከቱ።",
    },
}

# Telegram only (D-102). Telegram costs nothing per message, so these never
# make a template SMS-worthy: SMS still uses ORDER_TEXTS alone. Where both
# exist, Telegram uses its own: a seller's new order and its reminder carry
# Accept and Decline buttons, which an SMS cannot.
TELEGRAM_TEXTS: dict[str, dict[str, str]] = {
    # -- to the shop's order handlers ------------------------------------------------
    "order.placed_for_seller": {
        "en": "MarkX: new order {code}. Tap Accept or Decline below before the deadline. "
        "The order's page says MarkX's fee. /orders shows every order waiting for you.",
        "am": "ማርክኤክስ፦ አዲስ ትዕዛዝ {code}። ጊዜው ሳያልፍ ከታች «ተቀበል» ወይም «አትቀበል»ን ይጫኑ። "
        "የማርክኤክስ ክፍያው በትዕዛዙ ገጽ ላይ ይታያል። እርስዎን የሚጠብቁ ትዕዛዞችን ሁሉ /orders ያሳያል።",
    },
    "order.approaching_response_deadline": {
        "en": "MarkX: order {code} is still waiting for your answer and expires in a few "
        "minutes. Tap Accept or Decline below.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} መልስዎን እየጠበቀ ነው፤ በጥቂት ደቂቃዎች ውስጥ ጊዜው ያልፋል። "
        "ከታች «ተቀበል» ወይም «አትቀበል»ን ይጫኑ።",
    },
    # The last days of an order that a shop has accepted (D-184). `kept` adds the day.
    "order.pick_up_waits": {
        "en": "MarkX: order {code} is packed and waits for you at the shop. Bring your handover code.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ታሽጎ በሱቁ ይጠብቅዎታል። የማስረከቢያ ኮድዎን ይዘው ይምጡ።",
    },
    "order.pick_up_last_days": {
        "en": "MarkX: order {code} still waits for you at the shop, and not for long any more. Pick it "
        "up, or call the shop.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} አሁንም በሱቁ ይጠብቅዎታል፤ የቀረው ጊዜ ግን ጥቂት ነው። ይውሰዱት፣ ወይም ለሱቁ ይደውሉ።",
    },
    "order.pick_up_last_days_for_seller": {
        "en": "MarkX: the buyer has not picked up order {code} yet. Call them.",
        "am": "ማርክኤክስ፦ ገዢው ትዕዛዝ {code}ን ገና አልወሰዱም። ይደውሉላቸው።",
    },
    "order.not_sent_in_time": {
        "en": "MarkX: order {code} is late. The time in which it should have come is over, and the shop "
        "has not sent it yet. On its page you can call the shop, or cancel it.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ዘግይቷል። መድረስ የነበረበት ጊዜ አልፏል፤ ሱቁም ገና አልላከውም። በትዕዛዙ ገጽ ላይ ለሱቁ መደወል "
        "ወይም ትዕዛዙን መሰረዝ ይችላሉ።",
    },
    "order.not_sent_in_time_for_seller": {
        "en": "MarkX: order {code} is late. The time that was promised to the buyer is over, and it is "
        "not marked as sent. Send it now, or call the buyer, who can cancel it.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ዘግይቷል። ለገዢው ቃል የተገባው ጊዜ አልፏል፤ እንደተላከም አልተመዘገበም። አሁኑኑ ይላኩት፣ ወይም "
        "ለገዢው ይደውሉ፤ ገዢው ሊሰርዙት ይችላሉ።",
    },
    "order.completed_for_seller": {
        "en": "MarkX: order {code} is completed.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ተጠናቋል።",
    },
    "order.cancelled_not_fulfilled_for_seller": {
        "en": "MarkX: order {code} was cancelled because it was not completed in time.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} በጊዜው ስላልተጠናቀቀ ተሰርዟል።",
    },
    "order.problem_buyer_added": {
        "en": "MarkX: the buyer added to the problem report on order {code}.",
        "am": "ማርክኤክስ፦ ገዢው ስለ ትዕዛዝ {code} ችግር ተጨማሪ ጽፈዋል።",
    },
    # How a problem is settled, step by step (D-176).
    "order.problem_reminder_for_seller": {
        "en": "MarkX: the buyer of order {code} still waits for your answer to the problem. If you say nothing, MarkX staff decide without you.",
        "am": (
            "ማርክኤክስ፦ የትዕዛዝ {code} ገዢ ስለ ችግሩ መልስዎን አሁንም ይጠብቃሉ። ምንም መልስ ካልሰጡ የማርክኤክስ ሰራተኞች ያለ እርስዎ "
            "ይወስናሉ።"
        ),
    },
    "order.problem_agreed_for_seller": {
        "en": "MarkX: the buyer of order {code} says yes to what you offered. Open the order: it says what to do now, and until when.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ገዢ ባቀረቡት ተስማምተዋል። ትዕዛዙን ይክፈቱ፦ አሁን ምን ማድረግ እንዳለብዎትና እስከ መቼ እንደሆነ ይናገራል።",
    },
    "order.problem_with_staff_for_seller": {
        "en": "MarkX: the problem with order {code} is with MarkX staff now. They read both sides and decide. You can still write on the order.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ችግር አሁን በማርክኤክስ ሰራተኞች እጅ ነው። የሁለቱንም ወገን አንብበው ይወስናሉ። በትዕዛዙ ገጽ አሁንም መጻፍ ይችላሉ።",
    },
    "order.problem_not_there_for_seller": {
        "en": "MarkX: the buyer of order {code} says that what was settled is not there yet. MarkX staff look at it now.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ገዢ የተወሰነው ገና አልደረሰኝም ብለዋል። የማርክኤክስ ሰራተኞች አሁን ይመለከቱታል።",
    },
    "order.problem_settled_for_seller": {
        "en": "MarkX: the problem with order {code} is settled. Open the order to see how it ended.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ችግር ተፈትቷል። እንዴት እንዳበቃ ለማየት ትዕዛዙን ይክፈቱ።",
    },
    "order.problem_decided_for_seller": {
        "en": "MarkX decided the problem with order {code}. Open the order: it says what you have to do now, and until when.",
        "am": (
            "ማርክኤክስ በትዕዛዝ {code} ችግር ላይ ወስኗል። ትዕዛዙን ይክፈቱ፦ አሁን ምን ማድረግ እንዳለብዎትና እስከ መቼ እንደሆነ ይናገራል።"
        ),
    },
    # The weekly message (S-26): counts only, never money, names or products.
    "seller.weekly_report": {
        "en": "MarkX weekly report, week from {week}: {received} orders received, "
        "{confirmed} accepted, {completed} completed. {to_confirm} of your prices need "
        "checking: send /checkin if they are all still right.",
        "am": "የማርክኤክስ ሳምንታዊ ሪፖርት፣ ከ{week} ጀምሮ ያለው ሳምንት፦ {received} ትዕዛዞች ደርሰዋል፣ "
        "{confirmed} ተቀብለዋል፣ {completed} ተጠናቀዋል። {to_confirm} ዋጋዎችዎ መረጋገጥ አለባቸው፤ "
        "ሁሉም አሁንም ትክክል ከሆኑ /checkin ይላኩ።",
    },
    # What MarkX decided about an application, as its page promises (D-156, D-159): never why,
    # which stands on that page.
    "seller.application_approved": {
        "en": "MarkX: your shop is approved. Press the button below, and put up your first product.",
        "am": "ማርክኤክስ፦ ሱቅዎ ጸድቋል። ከታች ያለውን ቁልፍ ይጫኑና የመጀመሪያ ምርትዎን ያስገቡ።",
    },
    "seller.application_rejected": {
        "en": "MarkX: your shop's application was not approved. Press the button below to read more.",
        "am": "ማርክኤክስ፦ የሱቅዎ ማመልከቻ አልጸደቀም። ተጨማሪ ለማንበብ ከታች ያለውን ቁልፍ ይጫኑ።",
    },
    # Said of a paper that is not right, and of one more that staff ask for.
    "seller.documents_requested": {
        "en": "MarkX: your shop's application needs something more. Press the button below: the page says what.",
        "am": "ማርክኤክስ፦ ለሱቅዎ ማመልከቻ ተጨማሪ ነገር ያስፈልጋል። ከታች ያለውን ቁልፍ ይጫኑ፦ ገጹ ምን እንደሆነ ይናገራል።",
    },
    # The words that MarkX itself shows (D-195): before, Telegram said only that there is a message.
    "auth.telegram_removal_started": {
        "en": (
            "MarkX: Your Telegram account is being taken off your MarkX account for good. If "
            "it was not you, contact MarkX support at once; if we sent you an email about "
            "it, the link in it keeps everything as it was."
        ),
        "am": (
            "ማርክኤክስ፦ የቴሌግራም መለያዎ ከማርክኤክስ መለያዎ ለዘለቄታው እየተነሳ ነው። እርስዎ ካልሆኑ ወዲያውኑ የማርክኤክስ ድጋፍን "
            "ያነጋግሩ፤ ስለዚህ ጉዳይ ኢሜይል ልከንልዎ ከሆነ በውስጡ ያለው ሊንክ ሁሉንም እንደነበረ ያደርጋል።"
        ),
    },
    "auth.telegram_removed": {
        "en": (
            "MarkX: The Telegram account, and the phone number that came with it, no longer "
            "belong to your MarkX account. You can connect another one."
        ),
        "am": (
            "ማርክኤክስ፦ የቴሌግራም መለያውና ከእሱ ጋር የመጣው ስልክ ቁጥር ከእንግዲህ ከማርክኤክስ መለያዎ ጋር የተያያዙ አይደሉም። ሌላ "
            "ማገናኘት ይችላሉ።"
        ),
    },
    "invitation.not_confirmed": {
        "en": "MarkX: An invitation you accepted has ended. Nothing was added to your account.",
        "am": "ማርክኤክስ፦ የተቀበሉት ግብዣ አብቅቷል። ወደ መለያዎ ምንም አልተጨመረም።",
    },
    "offer.removed_by_staff": {
        "en": "MarkX took one of your listings down. See your offers.",
        "am": "ማርክኤክስ ከዕቃዎችዎ አንዱን ከገጹ አስወግዷል። አቅርቦቶችዎን ይመልከቱ።",
    },
    "offer.restored_by_staff": {
        "en": "MarkX lifted the takedown of one of your listings. You can list it again.",
        "am": "ማርክኤክስ ከዕቃዎችዎ በአንዱ ላይ የነበረውን እገዳ አንስቷል። እንደገና ለሽያጭ ማውጣት ይችላሉ።",
    },
    "report.resolved": {
        "en": "MarkX finished looking at your report. Thank you.",
        "am": "ማርክኤክስ ሪፖርትዎን ተመልክቶ ጨርሷል። እናመሰግናለን።",
    },
    "review.received_for_seller": {
        "en": "MarkX: A buyer reviewed your shop.",
        "am": "ማርክኤክስ፦ አንድ ገዢ ሱቅዎን ገምግሟል።",
    },
    "review.seller_replied": {
        "en": "MarkX: The shop replied to your review.",
        "am": "ማርክኤክስ፦ ሱቁ ለግምገማዎ መልስ ሰጥቷል።",
    },
    "seller.payout_account_changed": {
        "en": ("MarkX: Your shop's payout account was changed. If it was not you, tell MarkX now."),
        "am": "ማርክኤክስ፦ የሱቅዎ የክፍያ መቀበያ ሂሳብ ተቀይሯል። እርስዎ ካልሆኑ አሁኑኑ ለማርክኤክስ ይንገሩ።",
    },
    "seller.reinstated": {
        "en": "MarkX: Your shop is active again.",
        "am": "ማርክኤክስ፦ ሱቅዎ እንደገና ንቁ ነው።",
    },
    "seller.suspended": {
        "en": "MarkX: Your shop is suspended. Contact MarkX.",
        "am": "ማርክኤክስ፦ ሱቅዎ ታግዷል። ማርክኤክስን ያነጋግሩ።",
    },
    "seller.verification_level_changed": {
        "en": "MarkX: Your shop's verification level changed.",
        "am": "ማርክኤክስ፦ የሱቅዎ የማረጋገጫ ደረጃ ተቀይሯል።",
    },
    "seller.paper_refused": {
        "en": "MarkX did not accept a paper that your shop sent. Press the button below: the page says why, "
        "and there you send another one.",
        "am": "ማርክኤክስ ሱቅዎ የላከውን ሰነድ አልተቀበለም። ከታች ያለውን ቁልፍ ይጫኑ፦ ገጹ ለምን እንደሆነ ይናገራል፤ ሌላ ሰነድም እዚያ ይላካሉ።",
    },
    # What MarkX decided about a product that a shop suggested (D-195). Its name and why stand in MarkX.
    "seller.product_added": {
        "en": "MarkX: a product that you suggested is in the catalogue now. Press the button below, say "
        "your price, and buyers can order it.",
        "am": "ማርክኤክስ፦ የጠቆሙት ምርት አሁን በካታሎጉ ውስጥ ነው። ከታች ያለውን ቁልፍ ይጫኑና ዋጋዎን ያስገቡ፤ ከዚያ ገዢዎች ማዘዝ ይችላሉ።",
    },
    "seller.product_merged": {
        "en": "MarkX: a product that you suggested is in the catalogue already, under another name. Press "
        "the button below, and say your price there.",
        "am": "ማርክኤክስ፦ የጠቆሙት ምርት ቀድሞውኑ በሌላ ስም በካታሎጉ ውስጥ አለ። ከታች ያለውን ቁልፍ ይጫኑና ዋጋዎን እዚያ ያስገቡ።",
    },
    "seller.product_declined": {
        "en": "MarkX: a product that you suggested was not taken into the catalogue. Press the button "
        "below to read more.",
        "am": "ማርክኤክስ፦ የጠቆሙት ምርት በካታሎጉ ውስጥ አልገባም። ተጨማሪ ለማንበብ ከታች ያለውን ቁልፍ ይጫኑ።",
    },
    # A shop that is away (D-171).
    "seller.away_unanswered": {
        "en": "MarkX: your last {count} orders passed without an answer, so MarkX has your shop as "
        "away now. Buyers see your goods and cannot order them. Are you there? One press on the "
        "button below, and they can order again at once. Was it a day of rest? Say your hours, and "
        "no order passes while you are closed.",
        "am": (
            "ማርክኤክስ፦ የመጨረሻዎቹ {count} ትዕዛዞችዎ ያለ መልስ አልፈዋል፤ ስለዚህ ማርክኤክስ አሁን ሱቅዎን ለጊዜው ዝግ አድርጎ "
            "መዝግቧል። ገዢዎች ዕቃዎችዎን ያያሉ፣ ማዘዝ ግን አይችሉም። አሉ? ከታች ያለውን ቁልፍ አንድ ጊዜ ሲጫኑ ገዢዎች ወዲያውኑ እንደገና "
            "ማዘዝ ይችላሉ። የእረፍት ቀን ነበር? የሥራ ሰዓትዎን ያስገቡ፤ ሱቅዎ ዝግ ሲሆን ምንም ትዕዛዝ አያልፍም።"
        ),
    },
    "seller.back_open": {
        "en": "MarkX: welcome back. Your shop takes orders again. Are your prices and stock still "
        "right? One press on the button below confirms all of them. If a price has changed, open "
        "your products and correct it first.",
        "am": (
            "ማርክኤክስ፦ እንኳን ደህና ተመለሱ። ሱቅዎ እንደገና ትዕዛዝ ይቀበላል። ዋጋዎችዎና የዕቃ ብዛቶችዎ አሁንም ትክክል ናቸው? ከታች "
            "ያለውን ቁልፍ አንድ ጊዜ ሲጫኑ ሁሉም ይረጋገጣሉ። ዋጋው የተቀየረ ካለ መጀመሪያ ምርቶችዎን ከፍተው ያስተካክሉት።"
        ),
    },
    # A shop's prices that nobody confirmed (D-139): counts and a day only.
    "seller.prices_ending": {
        "en": "MarkX: from {day} buyers can no longer order {soon} of your products. MarkX takes "
        "a product off sale when its price has not been confirmed for {limit} days. Are your "
        "prices and stock still right? One press on the button below keeps all of them on sale. "
        "If a price has changed, open your products and correct it first.",
        "am": (
            "ማርክኤክስ፦ ከ{day} ጀምሮ ገዢዎች {soon} ምርቶችዎን ማዘዝ አይችሉም። ማርክኤክስ ዋጋው ለ{limit} ቀናት ያልተረጋገጠ "
            "ምርትን ከሽያጭ ያወርዳል። ዋጋዎችዎና የዕቃ ብዛቶችዎ አሁንም ትክክል ናቸው? ከታች ያለውን ቁልፍ አንድ ጊዜ ሲጫኑ ሁሉም ሽያጭ ላይ "
            "ይቆያሉ። ዋጋው የተቀየረ ካለ መጀመሪያ ምርቶችዎን ከፍተው ያስተካክሉት።"
        ),
    },
    "seller.prices_hidden": {
        "en": "MarkX: buyers can no longer order {hidden} of your products. MarkX takes a product "
        "off sale when its price has not been confirmed for {limit} days. Are your prices and "
        "stock still right? One press on the button below puts all of them back on sale. If a "
        "price has changed, open your products and correct it first.",
        "am": (
            "ማርክኤክስ፦ ገዢዎች አሁን {hidden} ምርቶችዎን ማዘዝ አይችሉም። ማርክኤክስ ዋጋው ለ{limit} ቀናት ያልተረጋገጠ ምርትን "
            "ከሽያጭ ያወርዳል። ዋጋዎችዎና የዕቃ ብዛቶችዎ አሁንም ትክክል ናቸው? ከታች ያለውን ቁልፍ አንድ ጊዜ ሲጫኑ ሁሉም ወደ ሽያጭ "
            "ይመለሳሉ። ዋጋው የተቀየረ ካለ መጀመሪያ ምርቶችዎን ከፍተው ያስተካክሉት።"
        ),
    },
    "seller.prices_hidden_and_ending": {
        "en": "MarkX: buyers can no longer order {hidden} of your products, and {soon} more from "
        "{day}. MarkX takes a product off sale when its price has not been confirmed for {limit} "
        "days. Are your prices and stock still right? One press on the button below puts them "
        "back on sale and keeps the others. If a price has changed, open your products and "
        "correct it first.",
        "am": (
            "ማርክኤክስ፦ ገዢዎች አሁን {hidden} ምርቶችዎን ማዘዝ አይችሉም፤ ከ{day} ጀምሮ ደግሞ {soon} ተጨማሪ ምርቶችንም ማዘዝ "
            "አይችሉም። ማርክኤክስ ዋጋው ለ{limit} ቀናት ያልተረጋገጠ ምርትን ከሽያጭ ያወርዳል። ዋጋዎችዎና የዕቃ ብዛቶችዎ አሁንም ትክክል "
            "ናቸው? ከታች ያለውን ቁልፍ አንድ ጊዜ ሲጫኑ የወረዱት ይመለሳሉ፣ ሌሎቹም ይቆያሉ። ዋጋው የተቀየረ ካለ መጀመሪያ ምርቶችዎን ከፍተው "
            "ያስተካክሉት።"
        ),
    },
    # Somebody asked for a product that a search did not find (D-140). Not their words:
    # they are the person's own, and MarkX shows them.
    "request.added": {
        "en": "MarkX: a product you asked for is on MarkX now. Press the button below to see it.",
        "am": "ማርክኤክስ፦ የጠየቁት ምርት አሁን በማርክኤክስ ላይ አለ። ለማየት ከታች ያለውን ቁልፍ ይጫኑ።",
    },
    "request.not_yet": {
        "en": "MarkX: we looked for a product you asked for. It is not on MarkX yet. Your "
        "messages on MarkX say more.",
        "am": "ማርክኤክስ፦ የጠየቁትን ምርት ፈልገናል። ገና በማርክኤክስ ላይ የለም። በማርክኤክስ መልዕክቶችዎ ውስጥ ተጨማሪ ያገኛሉ።",
    },
    # -- to the shop's owner and finance: MarkX's monthly fee bill (D-116) ---------------
    # No amount and no month in the message: the shop opens MarkX to read the bill.
    "bill.sent": {
        "en": "MarkX: your monthly MarkX fee bill is ready. Open it on MarkX: it says whether "
        "there is something to pay, and then how much, until when and where.",
        "am": "ማርክኤክስ፦ የወሩ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያዎ ዝግጁ ነው። በማርክኤክስ ላይ ይክፈቱት፦ የሚከፍሉት እንዳለ፣ "
        "ካለም ስንት፣ እስከ መቼና የት እንደሚከፍሉ ይናገራል።",
    },
    "bill.covered": {
        "en": "MarkX: your monthly MarkX fee bill is ready, and there is nothing to pay: what you "
        "paid too much before covers it.",
        "am": "ማርክኤክስ፦ የወሩ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያዎ ዝግጁ ነው፤ የሚከፍሉት የለም፦ ከዚህ በፊት በብልጫ የከፈሉት ይሸፍነዋል።",
    },
    "bill.overdue": {
        "en": "MarkX: your MarkX fee bill has reached its due day and is not paid yet. Please pay "
        "soon and press “I have paid”: an unpaid bill pauses your shop's new orders.",
        "am": "ማርክኤክስ፦ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያዎ የመክፈያ ቀኑ ደርሷል፤ ገና አልተከፈለም። እባክዎ በቅርቡ ይክፈሉና «ከፍያለሁ»ን "
        "ይጫኑ፤ ያልተከፈለ መጠየቂያ አዳዲስ ትዕዛዞችን ያቆማል።",
    },
    "bill.paused": {
        "en": "MarkX: your shop's new orders are paused because a MarkX fee bill is unpaid. "
        "Orders already placed continue. Pay the bill, open it and press “I have paid”.",
        "am": "ማርክኤክስ፦ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ ስላልተከፈለ የሱቅዎ አዳዲስ ትዕዛዞች ቆመዋል። ቀድመው የገቡት ይቀጥላሉ። "
        "ይክፈሉ፣ መጠየቂያውን ከፍተው «ከፍያለሁ»ን ይጫኑ።",
    },
    # Staff have looked twice and found no money: only the money itself lifts the pause (D-187).
    "bill.paused_nothing_came": {
        "en": "MarkX: your shop's new orders are paused because a MarkX fee bill is unpaid. Orders "
        "already placed continue. MarkX has looked for your payment twice and found no money, so "
        "“I have paid” does not start new orders again: they go on as soon as the money is here. "
        "Open the bill: it says what MarkX looked for.",
        "am": "ማርክኤክስ፦ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ ስላልተከፈለ የሱቅዎ አዳዲስ ትዕዛዞች ቆመዋል። ቀድመው የገቡት ይቀጥላሉ። "
        "ማርክኤክስ የከፈሉትን ሁለት ጊዜ ፈልጎ ምንም ገንዘብ አላገኘም፤ ስለዚህ «ከፍያለሁ» ማለት አዳዲስ ትዕዛዞችን አያስጀምርም፦ ገንዘቡ "
        "እንደደረሰ ይቀጥላሉ። የሂሳብ መጠየቂያውን ይክፈቱ፦ ማርክኤክስ የፈለገውን ይናገራል።",
    },
    "bill.overdue_nothing_came": {
        "en": "MarkX: your MarkX fee bill has reached its due day and is not paid yet. MarkX has "
        "looked for your payment twice and found no money. Please pay soon: an unpaid bill pauses "
        "your shop's new orders.",
        "am": "ማርክኤክስ፦ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያዎ የመክፈያ ቀኑ ደርሷል፤ ገና አልተከፈለም። ማርክኤክስ የከፈሉትን ሁለት ጊዜ ፈልጎ "
        "ምንም ገንዘብ አላገኘም። እባክዎ በቅርቡ ይክፈሉ፤ ያልተከፈለ መጠየቂያ የሱቅዎን አዳዲስ ትዕዛዞች ያቆማል።",
    },
    # Of a shop that has closed there is nothing to pause (D-187).
    "bill.overdue_closed": {
        "en": "MarkX: a MarkX fee bill of your closed shop has reached its due day and is not paid "
        "yet. Please pay soon and press “I have paid”.",
        "am": "ማርክኤክስ፦ የተዘጋው ሱቅዎ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ የመክፈያ ቀኑ ደርሷል፤ ገና አልተከፈለም። እባክዎ በቅርቡ "
        "ይክፈሉና «ከፍያለሁ»ን ይጫኑ።",
    },
    "bill.unpaid_closed": {
        "en": "MarkX: a MarkX fee bill of your closed shop is still unpaid. Please pay it. You can "
        "open another shop once it is paid.",
        "am": "ማርክኤክስ፦ የተዘጋው ሱቅዎ አንድ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ አሁንም አልተከፈለም። እባክዎ ይክፈሉ። ሌላ ሱቅ መክፈት "
        "የሚችሉት ከተከፈለ በኋላ ነው።",
    },
    "bill.paid": {
        "en": "MarkX: thank you. Your payment is written down, and the bill is paid.",
        "am": "ማርክኤክስ፦ እናመሰግናለን። ክፍያዎ ተመዝግቧል፤ የሂሳብ መጠየቂያውም ተከፍሏል።",
    },
    # The payment, and that new orders go on: one message (D-187).
    "bill.paid_open_again": {
        "en": "MarkX: thank you. Your payment is written down, and the bill is paid. Your shop takes "
        "new orders again.",
        "am": "ማርክኤክስ፦ እናመሰግናለን። ክፍያዎ ተመዝግቧል፤ የሂሳብ መጠየቂያውም ተከፍሏል። ሱቅዎ እንደገና አዳዲስ ትዕዛዞችን ይቀበላል።",
    },
    "bill.part_open_again": {
        "en": "MarkX: your payment is written down, and your shop takes new orders again. It was only "
        "a part of the bill: open it to see what is left and until when to pay it.",
        "am": "ማርክኤክስ፦ ክፍያዎ ተመዝግቧል፤ ሱቅዎም እንደገና አዳዲስ ትዕዛዞችን ይቀበላል። ከሂሳብ መጠየቂያው ከፊሉ ብቻ ነው የደረሰው፦ ምን "
        "እንደቀረና እስከ መቼ እንደሚከፍሉ ለማየት ይክፈቱት።",
    },
    "bill.part": {
        "en": "MarkX: your payment is written down. It was only a part of the bill: open it to see "
        "what is left and until when to pay it.",
        "am": "ማርክኤክስ፦ ክፍያዎ ተመዝግቧል። ከሂሳብ መጠየቂያው ከፊሉ ብቻ ነው የደረሰው፦ ምን እንደቀረና እስከ መቼ እንደሚከፍሉ ለማየት ይክፈቱት።",
    },
    # A later part gives no new days and starts no new orders (D-189): what does is said.
    "bill.part_still_stopped": {
        "en": "MarkX: your payment is written down. It was only a part of the bill: open it to see "
        "what is left and until when to pay it. Your shop's new orders stay stopped. They go on "
        "once the rest is paid: pay it, open the bill and press “I have paid”.",
        "am": "ማርክኤክስ፦ ክፍያዎ ተመዝግቧል። ከሂሳብ መጠየቂያው ከፊሉ ብቻ ነው የደረሰው፦ ምን እንደቀረና እስከ መቼ እንደሚከፍሉ ለማየት ይክፈቱት። "
        "የሱቅዎ አዳዲስ ትዕዛዞች አሁንም እንደቆሙ ናቸው። ቀሪው ሲከፈል ይቀጥላሉ፦ ይክፈሉ፣ መጠየቂያውን ከፍተው «ከፍያለሁ»ን ይጫኑ።",
    },
    "bill.part_another_stops": {
        "en": "MarkX: your payment is written down. It was only a part of the bill: open it to see "
        "what is left and until when to pay it. Your shop's new orders stay stopped: another MarkX "
        "fee bill is unpaid. They go on once every bill that stopped them is paid.",
        "am": "ማርክኤክስ፦ ክፍያዎ ተመዝግቧል። ከሂሳብ መጠየቂያው ከፊሉ ብቻ ነው የደረሰው፦ ምን እንደቀረና እስከ መቼ እንደሚከፍሉ ለማየት ይክፈቱት። "
        "የሱቅዎ አዳዲስ ትዕዛዞች አሁንም እንደቆሙ ናቸው፦ ያልተከፈለ ሌላ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ አለ። ያስቆሟቸው መጠየቂያዎች ሁሉ "
        "ሲከፈሉ ይቀጥላሉ።",
    },
    # Staff gave more time for one bill (D-189). The day and the word stand on its page.
    "bill.more_time": {
        "en": "MarkX: you have more time for a MarkX fee bill. Open it: it says until when, and what "
        "MarkX writes to you.",
        "am": "ማርክኤክስ፦ ለአንድ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ ተጨማሪ ጊዜ ተሰጥቶዎታል። ይክፈቱት፦ እስከ መቼ እንደሚከፍሉና ማርክኤክስ "
        "የጻፈልዎትን ይናገራል።",
    },
    "bill.more_time_open_again": {
        "en": "MarkX: you have more time for a MarkX fee bill, and your shop takes new orders again. "
        "Open the bill: it says until when to pay, and what MarkX writes to you.",
        "am": "ማርክኤክስ፦ ለአንድ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ ተጨማሪ ጊዜ ተሰጥቶዎታል፤ ሱቅዎም እንደገና አዳዲስ ትዕዛዞችን ይቀበላል። "
        "መጠየቂያውን ይክፈቱ፦ እስከ መቼ እንደሚከፍሉና ማርክኤክስ የጻፈልዎትን ይናገራል።",
    },
    "bill.more_time_still_stopped": {
        "en": "MarkX: you have more time for a MarkX fee bill. Open it: it says until when, and what "
        "MarkX writes to you. Your shop's new orders stay stopped: another MarkX fee bill is "
        "unpaid.",
        "am": "ማርክኤክስ፦ ለአንድ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ ተጨማሪ ጊዜ ተሰጥቶዎታል። ይክፈቱት፦ እስከ መቼ እንደሚከፍሉና ማርክኤክስ "
        "የጻፈልዎትን ይናገራል። የሱቅዎ አዳዲስ ትዕዛዞች አሁንም እንደቆሙ ናቸው፦ ያልተከፈለ ሌላ የማርክኤክስ ክፍያ የሂሳብ መጠየቂያ አለ።",
    },
    "bill.nothing": {
        "en": "MarkX: we looked for the payment that you told us of, and no money came. Open the bill: "
        "it says what we looked for. Check the reference, and tell us again.",
        "am": "ማርክኤክስ፦ የነገሩንን ክፍያ ፈልገናል፤ ምንም ገንዘብ አልደረሰም። የሂሳብ መጠየቂያውን ይክፈቱ፦ የፈለግነውን ይናገራል። "
        "የማጣቀሻ ቁጥሩን ያረጋግጡና እንደገና ይንገሩን።",
    },
    "bill.resumed": {
        "en": "MarkX: your shop takes new orders again.",
        "am": "ማርክኤክስ፦ ሱቅዎ እንደገና አዳዲስ ትዕዛዞችን ይቀበላል።",
    },
    # -- to the buyer (C-10) -------------------------------------------------------------
    "order.placed": {
        "en": "MarkX: your order {code} was sent to the shop. You will hear here as soon as "
        "it answers.",
        "am": "ማርክኤክስ፦ ትዕዛዝዎ {code} ወደ ሱቁ ተልኳል። ሱቁ መልስ እንደሰጠ እዚህ ይነገርዎታል።",
    },
    "order.next_best_offer": {
        "en": "MarkX: another shop has what you ordered in {code}. Open MarkX to see the offer.",
        "am": "ማርክኤክስ፦ በ{code} ያዘዙት ዕቃ ሌላ ሱቅ ጋር አለ። አቅርቦቱን በማርክኤክስ ይመልከቱ።",
    },
    "order.ready": {
        "en": "MarkX: order {code} is packed and ready. It will be on its way soon.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ታሽጎ ዝግጁ ነው። በቅርቡ ይላካል።",
    },
    "order.delivery_failed": {
        "en": "MarkX: the shop says that the delivery of order {code} did not succeed. Did you get "
        "this order? Please say yes or no on your order page, within {answer_days} days. It also shows what "
        "happens next.",
        "am": "ማርክኤክስ፦ ሱቁ የትዕዛዝ {code} ማድረስ እንዳልተሳካ ይገልጻል። ይህ ትዕዛዝ ደርሶዎታል? በ{answer_days} ቀናት ውስጥ በትዕዛዝ ገጽዎ «አዎ» "
        "ወይም «አይ» ይበሉ። ቀጥሎ የሚሆነውንም እዚያ ያያሉ።",
    },
    # The rider said so on the page of the link (D-161), and not the shop (D-164).
    "order.delivery_failed_by_rider": {
        "en": "MarkX: the rider says that the delivery of order {code} did not succeed. Did you get "
        "this order? Please say yes or no on your order page, within {answer_days} days. It also shows what "
        "happens next.",
        "am": "ማርክኤክስ፦ ሞተረኛው የትዕዛዝ {code} ማድረስ እንዳልተሳካ ይገልጻል። ይህ ትዕዛዝ ደርሶዎታል? በ{answer_days} ቀናት ውስጥ በትዕዛዝ ገጽዎ «አዎ» "
        "ወይም «አይ» ይበሉ። ቀጥሎ የሚሆነውንም እዚያ ያያሉ።",
    },
    "order.returned": {
        "en": "MarkX: the shop says that order {code} went back to it. Did you get this order? If "
        "you have not told us yet, please say yes or no on your order page, within {answer_days} days.",
        "am": "ማርክኤክስ፦ ሱቁ ትዕዛዝ {code} ወደ እሱ እንደተመለሰ ይገልጻል። ይህ ትዕዛዝ ደርሶዎታል? እስካሁን ካልነገሩን በ{answer_days} ቀናት ውስጥ በትዕዛዝ "
        "ገጽዎ «አዎ» ወይም «አይ» ይበሉ።",
    },
    "order.payment_recorded": {
        "en": "MarkX: the shop recorded your payment for order {code}.",
        "am": "ማርክኤክስ፦ ሱቁ ለትዕዛዝ {code} ክፍያዎን መዝግቧል።",
    },
    "order.handover_code_reissued": {
        "en": "MarkX: you have a new handover code for order {code}. Open MarkX to see it.",
        "am": "ማርክኤክስ፦ ለትዕዛዝ {code} አዲስ የማስረከቢያ ኮድ አለዎት። በማርክኤክስ ይመልከቱት።",
    },
    "order.problem_seller_replied": {
        "en": "MarkX: the shop answered your problem report on order {code}.",
        "am": "ማርክኤክስ፦ ሱቁ በትዕዛዝ {code} ላይ ላሳወቁት ችግር መልስ ሰጥቷል።",
    },
    # How a problem is settled, step by step (D-176).
    "order.problem_offer": {
        "en": "MarkX: the shop answered the problem with order {code} and offers something. Open the order and say yes or no.",
        "am": "ማርክኤክስ፦ ሱቁ ለትዕዛዝ {code} ችግር መልስ ሰጥቷል፤ የሚያቀርበውም አለ። ትዕዛዙን ከፍተው «አዎ» ወይም «አይ» ይበሉ።",
    },
    "order.problem_offer_again": {
        "en": "MarkX: the shop's offer for order {code} still waits for your yes or no.",
        "am": "ማርክኤክስ፦ ሱቁ ለትዕዛዝ {code} ያቀረበው አሁንም «አዎ» ወይም «አይ» እንዲሉ ይጠብቃል።",
    },
    "order.problem_not_agreed": {
        "en": "MarkX: the shop does not agree about order {code}. MarkX staff read both sides and decide. You can still write on the order.",
        "am": "ማርክኤክስ፦ ሱቁ ስለ ትዕዛዝ {code} አልተስማማም። የማርክኤክስ ሰራተኞች የሁለቱንም ወገን አንብበው ይወስናሉ። በትዕዛዙ ገጽ አሁንም መጻፍ ይችላሉ።",
    },
    "order.problem_with_staff": {
        "en": "MarkX: the problem with order {code} is with MarkX staff now. They read both sides and decide. You can still write on the order.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ችግር አሁን በማርክኤክስ ሰራተኞች እጅ ነው። የሁለቱንም ወገን አንብበው ይወስናሉ። በትዕዛዙ ገጽ አሁንም መጻፍ ይችላሉ።",
    },
    "order.problem_is_it_there": {
        "en": "MarkX: the shop says that what was settled about order {code} is done. Is it there? Open the order and say yes or no.",
        "am": "ማርክኤክስ፦ ሱቁ ስለ ትዕዛዝ {code} የተወሰነውን ፈጽሜያለሁ ብሏል። ደርሶዎታል? ትዕዛዙን ከፍተው «አዎ፣ ደርሶኛል» ወይም «ገና አልደረሰኝም» ይበሉ።",
    },
    "order.problem_is_it_there_again": {
        "en": "MarkX: once more about order {code}: is what the shop promised there? If you say nothing until tomorrow, it counts as done.",
        "am": "ማርክኤክስ፦ ስለ ትዕዛዝ {code} አንዴ ደግመን እንጠይቅ፦ ሱቁ ቃል የገባው ደርሶዎታል? እስከ ነገ ምንም ካላሉ እንደተፈጸመ ይቆጠራል።",
    },
    "order.problem_settled": {
        "en": "MarkX: the problem with order {code} is settled. Open the order to see how it ended.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ችግር ተፈትቷል። እንዴት እንዳበቃ ለማየት ትዕዛዙን ይክፈቱ።",
    },
    "order.problem_decided": {
        "en": "MarkX decided the problem with order {code}. The shop has to act now: open the order to see what, and until when.",
        "am": (
            "ማርክኤክስ በትዕዛዝ {code} ችግር ላይ ወስኗል። አሁን የሚፈጽመው ሱቁ ነው፦ ምን እንደሆነና እስከ መቼ እንደሆነ ለማየት "
            "ትዕዛዙን ይክፈቱ።"
        ),
    },
}

# About the person's own account (D-130): what happened, and what to do if it
# was not them. No name, number, address or place: whoever reads the messages
# of this Telegram account may not be the account's owner.
ACCOUNT_TEXTS: dict[str, dict[str, str]] = {
    "auth.new_sign_in": {
        "en": "MarkX: someone just signed in to your account. If it was you, there is nothing to "
        "do. If not: open MarkX, go to Account, “Sign-in and security”, press “Sign out on every "
        "device”, then sign in again and change your password.",
        "am": "ማርክኤክስ፦ አሁን ወደ መለያዎ የገባ ሰው አለ። እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም። ካልሆኑ፦ ማርክኤክስን "
        "ይክፈቱ፣ በመለያዎ «መግቢያና ደህንነት» ውስጥ «በሁሉም መሣሪያዎች ውጣ»ን ይጫኑ፣ ከዚያ እንደገና ገብተው "
        "የይለፍ ቃልዎን ይቀይሩ።",
    },
    "auth.telegram_connected": {
        "en": "MarkX: this Telegram account is now connected to your MarkX account. You can sign "
        "in with it, and your MarkX messages also come here. If you did not connect it yourself "
        "on MarkX, contact MarkX support at once; “Disconnect Telegram” alone is not enough.",
        "am": (
            "ማርክኤክስ፦ ይህ የቴሌግራም መለያ አሁን ከማርክኤክስ መለያዎ ጋር ተገናኝቷል። በእሱ መግባት ይችላሉ፤ የማርክኤክስ መልዕክቶችዎም "
            "ወደዚህ ይመጣሉ። በማርክኤክስ ላይ ያገናኙት እርስዎ ራስዎ ካልሆኑ ወዲያውኑ የማርክኤክስ ድጋፍን ያነጋግሩ፤ «ቴሌግራምን አቋርጥ» "
            "ብቻውን በቂ አይደለም።"
        ),
    },
    "auth.email_added": {
        "en": "MarkX: an email address and a password were just added to your account, and can "
        "sign in to it. If it was not you: sign out on every device on your account page, and "
        "contact MarkX support at once.",
        "am": (
            "ማርክኤክስ፦ የኢሜይል አድራሻና የይለፍ ቃል አሁን ወደ መለያዎ ተጨምረዋል፤ በእነሱ መግባት ይቻላል። እርስዎ ካልሆኑ፦ በመለያ ገጽዎ "
            "በሁሉም መሣሪያዎች ይውጡ፣ ወዲያውኑም የማርክኤክስ ድጋፍን ያነጋግሩ።"
        ),
    },
    "auth.email_corrected": {
        "en": "MarkX: the email address of your account was just corrected. You sign in with the "
        "new one now. If it was not you: change your password, sign out on every device, and "
        "contact MarkX support at once.",
        "am": (
            "ማርክኤክስ፦ የመለያዎ የኢሜይል አድራሻ አሁን ተስተካክሏል፤ ከአሁን በኋላ በአዲሱ ይገባሉ። እርስዎ ካልሆኑ፦ የይለፍ ቃልዎን "
            "ይቀይሩ፣ በሁሉም መሣሪያዎች ይውጡ፣ ወዲያውኑም የማርክኤክስ ድጋፍን ያነጋግሩ።"
        ),
    },
    "auth.password_changed": {
        "en": "MarkX: the password of your account was just changed, and every other device was "
        "signed out. If it was not you: choose a new one with “Forgot password?” on the sign-in "
        "page, and contact MarkX support.",
        "am": (
            "ማርክኤክስ፦ የመለያዎ የይለፍ ቃል አሁን ተቀይሯል፤ ሌሎች መሣሪያዎች ሁሉ ከመለያዎ ወጥተዋል። እርስዎ ካልሆኑ፦ በመግቢያ ገጹ "
            "«የይለፍ ቃልዎን ረሱ?» በሚለው አዲስ ይምረጡ፣ የማርክኤክስ ድጋፍንም ያነጋግሩ።"
        ),
    },
    "auth.phone_changed": {
        "en": "MarkX: the phone number of your account was changed to the number Telegram "
        "confirmed. If it was not you, contact MarkX support.",
        "am": "ማርክኤክስ፦ የመለያዎ ስልክ ቁጥር ቴሌግራም ወዳረጋገጠው ቁጥር ተቀይሯል። እርስዎ ካልሆኑ የማርክኤክስ ድጋፍን ያነጋግሩ።",
    },
    "auth.recovery_code_issued": {
        "en": "MarkX: MarkX support made a recovery code for your account. If you did not ask for "
        "it, sign in to MarkX now and cancel it on your account page: then it never works.",
        "am": (
            "ማርክኤክስ፦ የማርክኤክስ ድጋፍ ለመለያዎ የማስመለሻ ኮድ አዘጋጅቷል። እርስዎ ካልጠየቁ አሁኑኑ ወደ ማርክኤክስ ይግቡና በመለያ ገጽዎ "
            "ይሰርዙት፤ ያኔ ፈጽሞ አይሠራም።"
        ),
    },
    "auth.recovery_cancelled": {
        "en": "MarkX: a recovery code for your account was cancelled. It will never work.",
        "am": "ማርክኤክስ፦ ለመለያዎ የተዘጋጀ የማስመለሻ ኮድ ተሰርዟል። ፈጽሞ አይሠራም።",
    },
}
# A staff member's own keys (D-151).
ACCOUNT_TEXTS |= {
    "auth.staff_password_changed": {
        "en": "MarkX: your staff password was changed just now, and every other phone and computer "
        "was signed out. If it was not you, tell another super administrator, or whoever runs "
        "MarkX's server, at once.",
        "am": (
            "ማርክኤክስ፦ የሰራተኛ የይለፍ ቃልዎ አሁን ተቀይሯል፤ ሌሎች ስልኮችና ኮምፒውተሮች ሁሉ ከመለያዎ ወጥተዋል። እርስዎ ካልሆኑ ወዲያውኑ "
            "ለሌላ ዋና አስተዳዳሪ ወይም የማርክኤክስን ሰርቨር ለሚያስተዳድር ሰው ይንገሩ።"
        ),
    },
    "auth.staff_authenticator_changed": {
        "en": "MarkX: a new authenticator counts for your staff account from now on, and every "
        "other phone and computer was signed out. The old one no longer works. If it was not "
        "you, tell another super administrator, or whoever runs MarkX's server, at once.",
        "am": (
            "ማርክኤክስ፦ ከአሁን ጀምሮ ለሰራተኛ መለያዎ አዲስ የማረጋገጫ መተግበሪያ ቁልፍ ይሠራል፤ ሌሎች ስልኮችና ኮምፒውተሮች ሁሉ ከመለያዎ "
            "ወጥተዋል። የድሮው ከእንግዲህ አይሠራም። እርስዎ ካልሆኑ ወዲያውኑ ለሌላ ዋና አስተዳዳሪ ወይም የማርክኤክስን ሰርቨር ለሚያስተዳድር "
            "ሰው ይንገሩ።"
        ),
    },
    "auth.staff_authenticator_link": {
        "en": "MarkX: a link was made with which you can come back into your staff account: with a "
        "new password, a new authenticator, or both. Nothing has changed yet. If you did not ask "
        "for it, do not use a link that somebody sends you, and tell another super administrator, "
        "or whoever runs MarkX's server.",
        "am": (
            "ማርክኤክስ፦ እንደገና ወደ ሰራተኛ መለያዎ የሚገቡበት ሊንክ ተሠርቷል፦ በአዲስ የይለፍ ቃል፣ በአዲስ የማረጋገጫ መተግበሪያ ቁልፍ፣ "
            "ወይም በሁለቱም። እስካሁን የተቀየረ ነገር የለም። እርስዎ ካልጠየቁ ማንም የሚልክልዎትን ሊንክ አይጠቀሙ፤ ለሌላ ዋና አስተዳዳሪ "
            "ወይም የማርክኤክስን ሰርቨር ለሚያስተዳድር ሰው ይንገሩ።"
        ),
    },
}
TELEGRAM_TEXTS |= ACCOUNT_TEXTS
# The link itself, for the only super administrator (D-158): sent by the command on the
# server and by nothing else. The address stands behind the button, never in the words.
STAFF_LINK_BUTTON = {"en": "Open the link", "am": "ሊንኩን ክፈት"}
TELEGRAM_TEXTS |= {
    "auth.staff_link_here": {
        "en": "MarkX: this is your link back into your staff account, from whoever runs MarkX's "
        "server. It works once, for 24 hours, and only for you: do not pass it on. If you did not "
        "ask for it, do not press it, and tell them at once.",
        "am": (
            "ማርክኤክስ፦ እንደገና ወደ ሰራተኛ መለያዎ የሚገቡበት ሊንክ ይህ ነው፤ የላከልዎት የማርክኤክስን ሰርቨር የሚያስተዳድረው ሰው ነው። "
            "የሚሠራው አንድ ጊዜ ብቻ፣ ለ24 ሰዓት፣ ለእርስዎ ብቻ ነው፤ ለማንም አያስተላልፉት። እርስዎ ካልጠየቁ አይጫኑት፤ ወዲያውኑም ለዚያ "
            "ሰው ይንገሩ።"
        ),
    },
}
# Steps of a team that somebody waits for (D-127); until D-191 Telegram said only that there is a
# message. Never a name (D-092): MarkX's own page says who.
TELEGRAM_TEXTS |= {
    "seller.member_added": {
        "en": "MarkX: you are a member of a shop's team now. Press the button to open the shop.",
        "am": "ማርክኤክስ፦ አሁን የአንድ ሱቅ ቡድን አባል ነዎት። ሱቁን ለመክፈት ቁልፉን ይጫኑ።",
    },
    "seller.invitation_accepted": {
        "en": "MarkX: somebody accepted your invitation to your shop's team. Open the team to see "
        "who it is, and confirm: until then they see nothing.",
        "am": "ማርክኤክስ፦ አንድ ሰው ወደ ሱቅዎ ቡድን ያደረጉለትን ግብዣ ተቀብሏል። ማን እንደሆነ ለማየትና ለማረጋገጥ ቡድኑን ይክፈቱ፤ "
        "እስኪያረጋግጡ ድረስ ምንም አያይም።",
    },
    "staff.invitation_accepted": {
        "en": "MarkX: somebody accepted your invitation to MarkX's staff. Open the staff area to "
        "see who it is, and confirm: until then they see nothing.",
        "am": "ማርክኤክስ፦ አንድ ሰው ወደ ማርክኤክስ ሰራተኞች ያደረጉለትን ግብዣ ተቀብሏል። ማን እንደሆነ ለማየትና ለማረጋገጥ የሰራተኞችን ክፍል "
        "ይክፈቱ፤ እስኪያረጋግጡ ድረስ ምንም አያይም።",
    },
    "staff.invitation_confirmed": {
        "en": "MarkX: you are a member of MarkX's staff now. Sign in to the staff area with your "
        "staff password and the code of your authenticator app.",
        "am": "ማርክኤክስ፦ አሁን የማርክኤክስ ሰራተኛ ነዎት። በሰራተኛ የይለፍ ቃልዎና በማረጋገጫ መተግበሪያዎ ኮድ ወደ ሰራተኞች ክፍል ይግቡ።",
    },
}
# What the rider said with the link of one delivery (D-161), to the shop.
TELEGRAM_TEXTS |= {
    "order.rider_handed_over_for_seller": {
        "en": "MarkX: the rider handed over order {code}, with the buyer's code. Write down the "
        "payment on the order's page.",
        "am": "ማርክኤክስ፦ ሞተረኛው ትዕዛዝ {code}ን በገዢው ኮድ አስረክቧል። ክፍያውን በትዕዛዙ ገጽ ላይ ይመዝግቡ።",
    },
    "order.rider_did_not_deliver_for_seller": {
        "en": "MarkX: the rider could not hand over order {code}. The reason stands on the order's "
        "page: send it again there, or take it back.",
        "am": "ማርክኤክስ፦ ሞተረኛው ትዕዛዝ {code}ን ማስረከብ አልቻለም። ምክንያቱ በትዕዛዙ ገጽ ላይ አለ፤ እዚያ እንደገና ይላኩት ወይም መልሰው ይውሰዱት።",
    },
}
# An order that the shop says did not reach its buyer (D-134).
TELEGRAM_TEXTS |= {
    "order.did_you_get_it": {
        "en": "MarkX: the shop sent order {code} to you some days ago and has not told MarkX what "
        "came of it. Did you get this order? Please say yes or no on your order page, within {answer_days} "
        "days.",
        "am": "ማርክኤክስ፦ ሱቁ ትዕዛዝ {code}ን ከጥቂት ቀናት በፊት ልኮልዎታል፤ ምን እንደሆነ ግን ለማርክኤክስ አልገለጸም። ይህ ትዕዛዝ ደርሶዎታል? "
        "በ{answer_days} ቀናት ውስጥ በትዕዛዝ ገጽዎ «አዎ» ወይም «አይ» ይበሉ።",
    },
    "order.received_after_all_for_seller": {
        "en": "MarkX: the buyer of order {code} says they got it. You marked it as failed or "
        "returned, or nobody marked it. MarkX staff look at it and may ask you on the order’s page "
        "in your Seller centre.",
        "am": "ማርክኤክስ፦ የትዕዛዝ {code} ገዢ ዕቃው እንደደረሳቸው ይገልጻሉ። እርስዎ እንዳልተሳካ ወይም እንደተመለሰ አመልክተዋል፣ ወይም ማንም "
        "አላመለከተም። የማርክኤክስ ሰራተኞች ይመለከቱታል፤ በሻጭ ማዕከልዎ በትዕዛዙ ገጽ ላይ ሊጠይቁዎት ይችላሉ።",
    },
    "order.talk": {
        "en": "MarkX: there is a new message about your order {code}. Open your order page to read "
        "and answer it.",
        "am": "ማርክኤክስ፦ ስለ ትዕዛዝዎ {code} አዲስ መልዕክት አለ። ለማንበብና መልስ ለመስጠት የትዕዛዝ ገጽዎን ይክፈቱ።",
    },
    "order.talk_for_seller": {
        "en": "MarkX: there is a new message about order {code}. Open the order in your Seller "
        "centre to read and answer it.",
        "am": "ማርክኤክስ፦ ስለ ትዕዛዝ {code} አዲስ መልዕክት አለ። ለማንበብና መልስ ለመስጠት በሻጭ ማዕከልዎ ትዕዛዙን ይክፈቱ።",
    },
    # True of what was brought and of what was picked up (D-187, D-192): never "delivered".
    "order.decided_delivered": {
        "en": "MarkX: thank you. MarkX staff decided that order {code} was handed over to you.",
        "am": "ማርክኤክስ፦ እናመሰግናለን። የማርክኤክስ ሰራተኞች ትዕዛዝ {code}ን እንደተረከቡ ወስነዋል።",
    },
    # The buyer could not show the code, and MarkX's staff called them (D-183).
    "order.confirmed_by_phone": {
        "en": "MarkX: order {code} counts as handed over, without the code: it was confirmed to MarkX’s "
        "staff by phone in your name. If it does not reach you, if something is wrong with it, or if it "
        "was not you on the phone, report a problem on your order page now.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} ያለ ኮዱ እንደተረከቡት ይቆጠራል፦ በእርስዎ ስም ለማርክኤክስ ሰራተኞች በስልክ ተረጋግጧል። ዕቃው ካልደረሰዎት፣ "
        "ችግር ካለበት፣ ወይም በስልክ የተናገሩት እርስዎ ካልሆኑ፣ አሁኑኑ በትዕዛዝ ገጽዎ ላይ ችግሩን ያሳውቁ።",
    },
    "order.confirmed_by_phone_for_seller": {
        "en": "MarkX: order {code} counts as handed over, without the code: the buyer confirmed it to "
        "MarkX by phone. If the goods are still with you or your rider, hand them over now. Then write "
        "down the payment on the order’s page.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code}ን ገዢው ያለ ኮዱ እንደተረከቡ ይቆጠራል፦ ለማርክኤክስ በስልክ አረጋግጠዋል። ዕቃው ገና በእርስዎ ወይም "
        "በሞተረኛዎ እጅ ካለ አሁኑኑ ያስረክቡ። ከዚያ ክፍያውን በትዕዛዙ ገጽ ላይ ይመዝግቡ።",
    },
    "order.decided_not_delivered": {
        "en": "MarkX: MarkX staff decided that order {code} was not handed over to you. The reason "
        "is on your order page.",
        "am": "ማርክኤክስ፦ የማርክኤክስ ሰራተኞች ትዕዛዝ {code}ን እንዳልተረከቡ ወስነዋል። ምክንያቱ በትዕዛዝ ገጽዎ ላይ አለ።",
    },
    "order.decided_delivered_for_seller": {
        "en": "MarkX: MarkX staff decided that order {code} was handed over. MarkX’s fee is charged "
        "as for every completed sale. The reason is on the order’s page; please check your stock.",
        "am": (
            "ማርክኤክስ፦ የማርክኤክስ ሰራተኞች ገዢው ትዕዛዝ {code}ን እንደተረከቡ ወስነዋል። እንደማንኛውም የተጠናቀቀ ሽያጭ የማርክኤክስ ክፍያ "
            "ይታሰባል። ምክንያቱ በትዕዛዙ ገጽ ላይ አለ፤ እባክዎ የዕቃ ብዛትዎን ያረጋግጡ።"
        ),
    },
    "order.decided_not_delivered_for_seller": {
        "en": "MarkX: MarkX staff decided that order {code} was not handed over. Nothing is "
        "charged.",
        "am": "ማርክኤክስ፦ የማርክኤክስ ሰራተኞች ገዢው ትዕዛዝ {code}ን እንዳልተረከቡ ወስነዋል። ምንም የማርክኤክስ ክፍያ አይታሰብም።",
    },
    "account.data_request_answered": {
        "en": "MarkX: MarkX has answered your request about your data. Open your account page, "
        "“Your data”, to read it.",
        "am": "ማርክኤክስ፦ ስለ መረጃዎ ላቀረቡት ጥያቄ ማርክኤክስ መልስ ሰጥቷል። ለማንበብ በመለያ ገጽዎ «የእርስዎ መረጃ»ን ይክፈቱ።",
    },
}
TELEGRAM_TEXTS["order.digital_not_received"] = {
    "en": "MarkX: the shop says it has not received your payment for order {code}. Open your order "
    "page to check where you paid and the payment’s reference, to correct it, to cancel, or to "
    "ask MarkX for help.",
    "am": (
        "ማርክኤክስ፦ ሱቁ የትዕዛዝ {code} ክፍያዎ እንዳልደረሰው ይገልጻል። የከፈሉበትንና የክፍያውን የማጣቀሻ ቁጥር ለማረጋገጥ፣ "
        "ለማስተካከል፣ ትዕዛዙን ለመሰረዝ ወይም የማርክኤክስን እርዳታ ለመጠየቅ የትዕዛዝ ገጽዎን ይክፈቱ።"
    ),
}
TELEGRAM_TEXTS["order.digital_ended_unpaid"] = {
    "en": "MarkX: the shop ended order {code}, because it did not receive your payment. If you did "
    "pay, contact MarkX support and have the payment’s reference at hand.",
    "am": (
        "ማርክኤክስ፦ ሱቁ ክፍያዎ ስላልደረሰው ትዕዛዝ {code}ን ዘግቷል። ከፍለው ከሆነ የክፍያውን የማጣቀሻ ቁጥር ይዘው የማርክኤክስ "
        "ድጋፍን ያነጋግሩ።"
    ),
}
# A digital order that was said to be paid, ended by MarkX staff (D-135).
TELEGRAM_TEXTS["order.ended_by_staff"] = {
    "en": "MarkX: MarkX staff ended order {code}. The reason is on your order page, and you can "
    "answer there for {after_end_days} days. MarkX never held your money: if you paid the shop, ask it to give the "
    "money back.",
    "am": (
        "ማርክኤክስ፦ የማርክኤክስ ሰራተኞች ትዕዛዝ {code}ን ዘግተዋል። ምክንያቱ በትዕዛዝ ገጽዎ ላይ አለ፤ እዚያ "
        "በ{after_end_days} ቀናት ውስጥ መልስ መስጠት ይችላሉ። ማርክኤክስ ገንዘብዎን ፈጽሞ አልያዘም፤ ለሱቁ ከፍለው ከሆነ "
        "ገንዘቡን እንዲመልስልዎ ሱቁን ይጠይቁ።"
    ),
}
TELEGRAM_TEXTS["order.ended_by_staff_for_seller"] = {
    "en": "MarkX: MarkX staff ended order {code}, whose buyer said they had paid. The reason is on "
    "the order’s page, and you can answer there for {after_end_days} days. If you did receive the money, give it "
    "back to the buyer.",
    "am": (
        "ማርክኤክስ፦ ገዢው ከፍያለሁ ያሉበትን ትዕዛዝ {code} የማርክኤክስ ሰራተኞች ዘግተዋል። ምክንያቱ በትዕዛዙ ገጽ ላይ አለ፤ እዚያ "
        "በ{after_end_days} ቀናት ውስጥ መልስ መስጠት ይችላሉ። ገንዘቡ ደርሶዎት ከሆነ ለገዢው ይመልሱ።"
    ),
}
# A Telegram account taken off for good (D-135). The first one goes to that very
# Telegram account, whoever has it now; it names no account and nobody.
TELEGRAM_TEXTS["telegram.removal_there"] = {
    "en": "MarkX: somebody signed in to a MarkX account, with its password, asked to take this "
    "Telegram account off it for good. From now on you cannot sign in to it with this Telegram "
    "account, and its messages no longer come here. It is done in {removal_days} days. If it was you, there is "
    "nothing to do. If the account is yours and it was not you: contact MarkX support at once. If "
    "MarkX sent an email to your own address, the link in it keeps everything as it was.",
    "am": (
        "ማርክኤክስ፦ የይለፍ ቃሉን አስገብቶ ወደ አንድ የማርክኤክስ መለያ የገባ ሰው ይህ የቴሌግራም መለያ ለዘለቄታው እንዲነሳ ጠይቋል። "
        "ከአሁን ጀምሮ በዚህ የቴሌግራም መለያ ወደዚያ መግባት አይችሉም፤ መልዕክቶቹም ወደዚህ አይመጡም። ከ{removal_days} ቀናት "
        "በኋላ ይፈጸማል። እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም። መለያው የእርስዎ ሆኖ እርስዎ ካልጠየቁ፦ ወዲያውኑ የማርክኤክስ "
        "ድጋፍን ያነጋግሩ። ማርክኤክስ ወደ ራስዎ አድራሻ ኢሜይል ልኮ ከሆነ፣ በውስጡ ያለው ሊንክ ሁሉንም እንደነበረ ያደርጋል።"
    ),
}
TELEGRAM_TEXTS["auth.telegram_removal_asked"] = {
    "en": "MarkX: somebody signed in to your MarkX account asked MarkX staff to take this Telegram "
    "account off it for good. Nothing has changed yet. If it was not you: contact MarkX support at "
    "once.",
    "am": (
        "ማርክኤክስ፦ ወደ ማርክኤክስ መለያዎ የገባ ሰው ይህ የቴሌግራም መለያ ለዘለቄታው እንዲነሳ የማርክኤክስ ሰራተኞችን ጠይቋል። እስካሁን "
        "ምንም አልተቀየረም። እርስዎ ካልጠየቁ፦ ወዲያውኑ የማርክኤክስ ድጋፍን ያነጋግሩ።"
    ),
}
TELEGRAM_TEXTS["auth.telegram_removal_ended"] = {
    "en": "MarkX: the request to take the Telegram account off your MarkX account has ended. Nothing "
    "has changed, and you can ask again. If you did not end it, contact MarkX support.",
    "am": (
        "ማርክኤክስ፦ የቴሌግራም መለያው ከማርክኤክስ መለያዎ እንዲነሳ የቀረበው ጥያቄ አብቅቷል። ምንም አልተቀየረም፤ እንደገና መጠየቅ "
        "ይችላሉ። ያበቃው በእርስዎ ካልሆነ የማርክኤክስ ድጋፍን ያነጋግሩ።"
    ),
}
TELEGRAM_TEXTS["auth.telegram_removal_called_back"] = {
    "en": "MarkX: this Telegram account stays with your MarkX account and can sign in again. Every "
    "phone and computer was signed out. Somebody who knew your password may have asked to take it "
    "off: sign in and choose a new password now.",
    "am": (
        "ማርክኤክስ፦ ይህ የቴሌግራም መለያ ከማርክኤክስ መለያዎ ጋር ይቆያል፤ እንደገናም መግባት ይችላል። ሁሉም ስልኮችና ኮምፒውተሮች "
        "ከመለያዎ ወጥተዋል። እንዲነሳ የጠየቀው የይለፍ ቃልዎን የሚያውቅ ሰው ሊሆን ይችላል፤ አሁን ገብተው አዲስ የይለፍ ቃል ይምረጡ።"
    ),
}
TELEGRAM_TEXTS["auth.telegram_removal_refused"] = {
    "en": "MarkX: MarkX staff did not agree to take the Telegram account off your MarkX account. "
    "Nothing has changed. Contact MarkX support if you still want it.",
    "am": (
        "ማርክኤክስ፦ የማርክኤክስ ሰራተኞች የቴሌግራም መለያውን ከማርክኤክስ መለያዎ ለማንሳት አልተስማሙም። ምንም አልተቀየረም። አሁንም "
        "ከፈለጉ የማርክኤክስ ድጋፍን ያነጋግሩ።"
    ),
}
# D-180. The day stands below (`ARRIVES`).
TELEGRAM_TEXTS["order.sent_by_transport"] = {
    "en": "MarkX: order {code} is on its way to you by bus or another transport. Your order "
    "page says with whom, the number to call and the day. Look at the goods there, then pay "
    "the shop and tell it your code by phone.",
    "am": "ማርክኤክስ፦ ትዕዛዝ {code} በአውቶቡስ ወይም በሌላ ትራንስፖርት ወደ እርስዎ በመምጣት ላይ ነው። በማን እንደሚመጣ፣ የሚደውሉበት "
    "ቁጥርና ቀኑ በትዕዛዝ ገጽዎ ላይ አሉ። ዕቃውን እዚያ አይተው ለሱቁ ይክፈሉ፣ ኮድዎንም በስልክ ይንገሩት።",
}
TELEGRAM_TEXTS["seller.payment_details_changed"] = {
    "en": "MarkX: where buyers pay you was just written or changed. "
    "If it was you, there is nothing to do. If not: correct it in your Seller centre under "
    "“Where buyers pay you”, change your password, sign out on every device, and contact MarkX "
    "support at once.",
    "am": (
        "ማርክኤክስ፦ ገዢዎች የሚከፍሉዎት ቦታ አሁን ተጽፏል ወይም ተቀይሯል። እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም። ካልሆኑ፦ በሻጭ "
        "ማዕከልዎ «ገዢዎች የሚከፍሉዎት ቦታ» ውስጥ ያስተካክሉት፣ የይለፍ ቃልዎን ይቀይሩ፣ በሁሉም መሣሪያዎች ይውጡ፣ ወዲያውኑም "
        "የማርክኤክስ ድጋፍን ያነጋግሩ።"
    ),
}

# The placeholders a Telegram text may use, each with the one parameter it
# is filled from (D-102). Besides the order code: the weekly message's week
# and counts, which must be plain whole numbers.
TELEGRAM_PLACEHOLDERS: dict[str, str] = {
    "code": "order_code",
    "week": "week_start",
    "received": "orders_received",
    "confirmed": "orders_confirmed",
    "completed": "completed",
    "to_confirm": "prices_to_confirm",
    # A price reminder's counts and day (D-139).
    "hidden": "hidden",
    "soon": "soon",
    "limit": "limit_days",
    "day": "first_day",
    # How many orders passed (D-171).
    "count": "count",
}


def _days_of_the_rules() -> dict[str, int]:
    """Days that a text names and the code has as a rule (D-145), read where the rule is."""
    from markx.accounts.telegram_removal import WAIT
    from markx.orders.paying import ANSWER_AFTER_END
    from markx.orders.received import ANSWER_WITHIN

    return {
        "answer_days": ANSWER_WITHIN.days,
        "after_end_days": ANSWER_AFTER_END.days,
        "removal_days": WAIT.days,
    }


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_COUNT = 1_000_000

# What a Telegram message says for a template with no text of its own: the
# person opens MarkX to read it. Telegram costs nothing per message, so every
# notification is pushed; SMS goes only for ORDER_TEXTS.
GENERIC_TEXT: dict[str, str] = {
    "en": "You have a new message from MarkX.",
    "am": "ከማርክኤክስ አዲስ መልዕክት አለዎት።",
}

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


class UnsafeText(Exception):
    """A text asked for a parameter that may not leave the server."""


def has_text(template: str) -> bool:
    return template in ORDER_TEXTS


def placeholders(text: str) -> set[str]:
    return set(_PLACEHOLDER.findall(text))


def render(template: str, params: Mapping[str, Any], language: str) -> str:
    """The outside text for one notification, in the person's language
    (Amharic unless they chose English). Only the order code is filled in."""
    lang = "en" if language == "en" else "am"
    words = ORDER_TEXTS.get(template, GENERIC_TEXT)[lang]
    used = placeholders(words)
    if not used <= ALLOWED_PLACEHOLDERS:
        raise UnsafeText(f"text for {template!r} uses {sorted(used - ALLOWED_PLACEHOLDERS)}")
    code = params.get("order_code")
    if "code" in used:
        if not isinstance(code, str) or not is_order_code(code):
            # Anything but a real order code is never filled into a message
            # that leaves the server.
            raise UnsafeText(f"text for {template!r} needs a plain order code")
        return words.replace("{code}", code)
    return words


# F-26 (decided by the founder; D-104): a seller order message in Telegram
# names the products ordered, on a line of its own under the words. Only for
# the store's own messages (`notifications.delivery` adds `product_names`
# only for a store's member allowed to handle that order), only the names
# `telegram_bot.products` makes (one short line of plain text), and never in
# an SMS: `render` above takes the order code alone.
PRODUCTS_PARAM = "product_names"
PRODUCTS_LINE: dict[str, str] = {
    "en": "Products: {products}",
    "am": "ምርቶች፦ {products}",
}
MAX_PRODUCTS_TEXT = 200
_NOT_ONE_PLAIN_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")

# D-145: a message about a shop's prices says which shop, for somebody who has two: its
# public name, on the first line, read when the message is sent (`offers/reminders.py`)
# and never in an SMS.
SHOP_PARAM = "shop_name"
# Also a message about a shop that is away, or back (D-171).
SHOP_TEMPLATES_PREFIX = ("seller.prices_", "seller.away_", "seller.back_")
SHOP_LINE: dict[str, str] = {"en": "Shop: {shop}", "am": "ሱቅ፦ {shop}"}
MAX_SHOP_TEXT = 200
# D-181: a message to a buyer about one part of an order from several shops says whose part it is,
# read when the message is sent (`orders/whose_part.py`) and never in an SMS.
PART_PARAM = "part_of_shop"
PART_LINE: dict[str, str] = {
    "en": "This is about the part of {shop}. This order has parts from other shops too.",
    "am": "ይህ ስለ {shop} ክፍል ነው። በዚህ ትዕዛዝ ውስጥ የሌሎች ሱቆች ክፍሎችም አሉ።",
}

# D-115 (the founder's request of 3 December 2026, part 3): a released
# licence key reaches its buyer "on their order page and in Telegram". The
# Telegram message of `DIGITAL_KEY_TEMPLATE` carries each key on a line of
# its own. `notifications.delivery` reads the keys from the order when the
# message is sent, only for the account that bought it and only while the
# item may be used; they are never stored with the notification and never
# go by SMS (`render` takes the order code alone). Keys longer in all than
# `MAX_DIGITAL_KEYS_TEXT` stay on the order page only, so the message always
# fits.
DIGITAL_KEY_PARAM = "digital_keys"
DIGITAL_KEY_TEMPLATE = "order.digital_released"
DIGITAL_KEY_LINE: dict[str, str] = {
    "en": "Licence key: {key}",
    "am": "የፈቃድ ቁልፍ፦ {key}",
}
MAX_DIGITAL_KEYS_TEXT = 600
MAX_DIGITAL_KEY_CHARS = 500


def digital_key_lines(keys: Any, language: str) -> str | None:
    """The key lines for the buyer's Telegram message, or None when they
    would not fit (the order page has them). Refuses anything but plain
    one-line keys."""
    lang = "en" if language == "en" else "am"
    if (
        not isinstance(keys, list | tuple)
        or not keys
        or not all(
            isinstance(key, str)
            and key.strip()
            and len(key) <= MAX_DIGITAL_KEY_CHARS
            and not _NOT_ONE_PLAIN_LINE.search(key)
            for key in keys
        )
    ):
        raise UnsafeText("licence keys must be plain one-line words")
    # Filled alone, so nothing in a key is read as a placeholder.
    text = "\n".join(DIGITAL_KEY_LINE[lang].replace("{key}", key) for key in keys)
    return text if len(text) <= MAX_DIGITAL_KEYS_TEXT else None


def _day_text(day: str, lang: str) -> str:
    """A day as the pages write it (C-05, D-106, D-187): "16 Nov 2026", in Amharic the
    Ethiopian date first. A date that does not exist is refused."""
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        raise UnsafeText("the week needs a real date") from None
    return date_in_words(parsed, lang)


# What the shop passes on to its rider (S-15, D-161), in both languages: nobody knows which
# one the rider reads. It names the shop and the order, never the buyer. The link comes with it
# when the bot sends it for the shop to forward (`markx/telegram_bot/rider_link.py`), and is in
# no table and no log: the message is written when it goes out.
RIDER_LINK_TEMPLATE = "rider.link_to_forward"
RIDER_LINK_WORDS: dict[str, str] = {
    "am": "ማርክኤክስ፦ ከ«{store}» የሚደርስ ዕቃ፣ ትዕዛዝ {code}። ምን እንደሚወስዱ፣ የት እንደሚያደርሱና እንዴት እንደሚያስረክቡ በዚህ ሊንክ ላይ አለ።",
    "en": "MarkX: a delivery from “{store}”, order {code}. The link says what to take, where to "
    "bring it and how to hand it over.",
}
_RIDER_LINK = re.compile(r"https?://[^/?#\s]+/am/rider#[0-9a-f]{64}")


# D-171: whoever orders from a shop that is closed hears when it answers.
CLOSED_NOW: dict[str, tuple[str, str]] = {
    "en": (
        "The shop is closed now. It opens on {when} and answers then.",
        "Not every shop is open now. The last of them opens on {when} and answers then.",
    ),
    "am": (
        "ሱቁ አሁን ዝግ ነው። {when} ይከፈታል፤ ያኔ መልስ ይሰጣል።",
        "አንዳንድ ሱቆች አሁን ዝግ ናቸው። የመጨረሻው {when} ይከፈታል፤ ያኔ መልስ ይሰጣል።",
    ),
}


def closed_now(params: Mapping[str, Any], lang: str) -> str:
    try:
        opens = datetime.fromisoformat(str(params["opens_at"]))
    except ValueError:
        raise UnsafeText("the shop's opening needs a real moment") from None
    one, several = CLOSED_NOW[lang]
    words = one if params.get("one_shop") else several
    return words.replace("{when}", moment_in_words(opens, lang))


# D-180: when goods for another town should arrive.
ARRIVES: dict[str, str] = {
    "en": "It should arrive on {day}.",
    "am": "የሚደርሰው {day} ነው ተብሎ ይጠበቃል።",
}
SENT_FAR = ("order.sent_by_transport", "order.sent_to_another_town")


def arrives(params: Mapping[str, Any], lang: str) -> str:
    try:
        day = date.fromisoformat(str(params["arrives_on"]))
    except ValueError:
        raise UnsafeText("the arrival needs a real day") from None
    return ARRIVES[lang].replace("{day}", day_in_words(day, lang))


# D-184: until which day an order is kept. Then MarkX cancels it (D-043).
KEPT: dict[str, tuple[str, str]] = {
    "en": (
        "It is kept for you until {day}. After that MarkX cancels it.",
        "It is kept until {day}. After that MarkX cancels it, and you can sell the pieces again.",
    ),
    "am": (
        "እስከ {day} ድረስ ይቀመጥልዎታል። ከዚያ በኋላ ማርክኤክስ ይሰርዘዋል።",
        "እስከ {day} ድረስ ይቀመጣል። ከዚያ በኋላ ማርክኤክስ ይሰርዘዋል፤ ዕቃዎቹንም እንደገና መሸጥ ይችላሉ።",
    ),
}
SAYS_UNTIL_WHEN = frozenset(
    {
        "order.ready_for_collection", "order.pick_up_waits", "order.pick_up_last_days",
        "order.pick_up_last_days_for_seller",
    }
)  # fmt: skip


def kept(template: str, params: Mapping[str, Any], lang: str) -> str:
    try:
        day = date.fromisoformat(str(params["last_day"]))
    except ValueError:
        raise UnsafeText("until when an order is kept needs a real day") from None
    to_buyer, to_shop = KEPT[lang]
    words = to_shop if template.endswith("_for_seller") else to_buyer
    return words.replace("{day}", day_in_words(day, lang))


# D-192: until when a buyer says yes or no to what a shop offers for a problem, and what happens then.
ANSWER_UNTIL: dict[str, str] = {
    "en": "Answer until {when}. If you have said nothing by then, MarkX staff decide.",
    "am": "እስከ {when} መልስ ይስጡ። እስከዚያ ምንም ካላሉ የማርክኤክስ ሰራተኞች ይወስናሉ።",
}
WAITS_FOR_AN_ANSWER = frozenset({"order.problem_offer", "order.problem_offer_again"})


def answer_until(params: Mapping[str, Any], lang: str) -> str:
    try:
        moment = datetime.fromisoformat(str(params["answer_until"]))
    except ValueError:
        raise UnsafeText("until when to answer needs a real moment") from None
    return ANSWER_UNTIL[lang].replace("{when}", moment_in_words(moment, lang))


# D-186: a reminder to pick goods up, while the shop is closed.
CLOSED_UNTIL: dict[str, str] = {
    "en": "The shop is closed until {when}.",
    "am": "ሱቁ እስከ {when} ድረስ ዝግ ነው።",
}
SAYS_WHEN_CLOSED = frozenset({"order.pick_up_waits", "order.pick_up_last_days"})


def closed_until(params: Mapping[str, Any], lang: str) -> str:
    try:
        opens = datetime.fromisoformat(str(params["closed_until"]))
    except ValueError:
        raise UnsafeText("until when a shop is closed needs a real moment") from None
    return CLOSED_UNTIL[lang].replace("{when}", moment_in_words(opens, lang))


# D-187: the same, of a shop that takes a break. What it has accepted goes on (D-171), so somebody
# may be there: the buyer calls first.
AWAY: dict[str, tuple[str, str]] = {
    "en": (
        "The shop is taking a break. It is back on {day}. Call it before you go there.",
        "The shop is taking a break. Call it before you go there.",
    ),
    "am": (
        "ሱቁ ለጊዜው ዝግ ነው። {day} እንደገና ይከፈታል። ከመሄድዎ በፊት ይደውሉለት።",
        "ሱቁ ለጊዜው ዝግ ነው። ከመሄድዎ በፊት ይደውሉለት።",
    ),
}


def away(params: Mapping[str, Any], lang: str) -> str:
    until, (back, nobody_knows) = str(params["away_back_on"]), AWAY[lang]
    if not until:
        return nobody_knows
    try:
        day = date.fromisoformat(until)
    except ValueError:
        raise UnsafeText("until when a shop is away needs a real day") from None
    return back.replace("{day}", day_in_words(day, lang))


def words_for_the_rider(store: str, code: str) -> str:
    return "\n".join(
        RIDER_LINK_WORDS[lang].replace("{code}", code).replace("{store}", store)
        for lang in ("am", "en")
    )


def _rider_link(params: Mapping[str, Any]) -> str:
    store, code, link = params.get("store"), params.get("order_code"), params.get("link")
    if (
        not isinstance(store, str) or not store.strip() or len(store) > MAX_SHOP_TEXT
        or _NOT_ONE_PLAIN_LINE.search(store) or not isinstance(code, str) or not is_order_code(code)
        or not isinstance(link, str) or not _RIDER_LINK.fullmatch(link)
    ):  # fmt: skip
        raise UnsafeText("the message for a rider needs a shop, an order code and its link")
    return f"{words_for_the_rider(store, code)}\n\n{link}"


def render_telegram(template: str, params: Mapping[str, Any], language: str) -> str:
    """The Telegram text for one notification (D-102): Telegram's own words
    where they exist, else the SMS words, else the generic line. Only the
    order code, the week and whole-number counts are ever filled in; a store's
    order message also gets its product names on a line of their own (F-26)."""
    lang = "en" if language == "en" else "am"
    if template == RIDER_LINK_TEMPLATE:
        return _rider_link(params)
    if template in staff_texts.TEMPLATES:  # to MarkX's own staff (D-146)
        try:
            return staff_texts.render(template, params, lang)
        except staff_texts.Unsafe as exc:
            raise UnsafeText(str(exc)) from None
    if template in step_texts.TEMPLATES:  # an important step of somebody else (D-190)
        try:
            return step_texts.render(template, params, lang)
        except step_texts.Missing as exc:
            raise UnsafeText(f"text for {template!r} needs {exc}") from None
    if template in question_texts.TEMPLATES:  # a question to a shop (D-172)
        try:
            said = question_texts.lines(template, params, lang, by_email=False)
        except question_texts.Missing:
            raise UnsafeText(f"text for {template!r} needs its question") from None
        return {"en": "MarkX: ", "am": "ማርክኤክስ፦ "}[lang] + "\n".join(said)
    if template in shop_texts.IN_TELEGRAM:  # of the shop's days (D-184)
        try:
            said = shop_texts.lines(template, params, lang, by_email=False)
        except shop_texts.Missing as exc:
            raise UnsafeText(f"text for {template!r} needs {exc}") from None
        return {"en": "MarkX: ", "am": "ማርክኤክስ፦ "}[lang] + "\n".join(said)
    words = (TELEGRAM_TEXTS.get(template) or ORDER_TEXTS.get(template) or GENERIC_TEXT)[lang]
    for name, days in _days_of_the_rules().items():
        words = words.replace("{" + name + "}", str(days))
    used = placeholders(words)
    if not used <= set(TELEGRAM_PLACEHOLDERS):
        raise UnsafeText(f"text for {template!r} uses {sorted(used - set(TELEGRAM_PLACEHOLDERS))}")
    for name in sorted(used):
        value = params.get(TELEGRAM_PLACEHOLDERS[name])
        if name == "code":
            if not isinstance(value, str) or not is_order_code(value):
                raise UnsafeText(f"text for {template!r} needs a plain order code")
            filled = value
        elif name in ("week", "day"):
            if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
                raise UnsafeText(f"text for {template!r} needs a plain date")
            filled = _day_text(value, lang)
        else:
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= MAX_COUNT:
                raise UnsafeText(f"text for {template!r} needs a whole number for {name!r}")
            filled = str(value)
        words = words.replace("{" + name + "}", filled)
    shop = params.get(SHOP_PARAM)
    if shop is not None and template.startswith(SHOP_TEMPLATES_PREFIX):
        if (
            not isinstance(shop, str)
            or not shop.strip()
            or len(shop) > MAX_SHOP_TEXT
            or _NOT_ONE_PLAIN_LINE.search(shop)
        ):
            raise UnsafeText(f"text for {template!r} needs one short line for the shop's name")
        words = SHOP_LINE[lang].replace("{shop}", shop) + "\n" + words
    if template == "order.placed" and params.get("opens_at") is not None:
        words += "\n" + closed_now(params, lang)
    if template in SENT_FAR and params.get("arrives_on") is not None:
        words += "\n" + arrives(params, lang)
    if template in WAITS_FOR_AN_ANSWER and params.get("answer_until") is not None:
        words += "\n" + answer_until(params, lang)
    if template in SAYS_WHEN_CLOSED and params.get("closed_until") is not None:
        words += "\n" + closed_until(params, lang)
    if template in SAYS_WHEN_CLOSED and params.get("away_back_on") is not None:
        words += "\n" + away(params, lang)
    if template in SAYS_UNTIL_WHEN and params.get("last_day") is not None:
        words += "\n" + kept(template, params, lang)
    part = params.get(PART_PARAM)
    if part is not None:
        if not isinstance(part, str) or not part.strip() or _NOT_ONE_PLAIN_LINE.search(part):
            raise UnsafeText(f"text for {template!r} needs one short line for the shop's name")
        words += "\n" + PART_LINE[lang].replace("{shop}", part[:MAX_SHOP_TEXT])
    names = params.get(PRODUCTS_PARAM)
    if names is not None:
        if not template.startswith("order.") or not params.get("seller_order_id"):
            raise UnsafeText(
                f"product names are only for a store's order messages, not {template!r}"
            )
        if (
            not isinstance(names, str)
            or not names.strip()
            or len(names) > MAX_PRODUCTS_TEXT
            or _NOT_ONE_PLAIN_LINE.search(names)
        ):
            raise UnsafeText(f"text for {template!r} needs one short line of product names")
        # Filled last and alone, so nothing in a name is read as a placeholder.
        words += "\n" + PRODUCTS_LINE[lang].replace("{products}", names)
    keys = params.get(DIGITAL_KEY_PARAM)
    if keys is not None:
        if (
            template != DIGITAL_KEY_TEMPLATE
            or not params.get("order_id")
            or params.get("seller_id")
            or names is not None
        ):
            raise UnsafeText(
                f"licence keys are only for the buyer's release message, not {template!r}"
            )
        lines = digital_key_lines(keys, lang)
        if lines is not None:
            words += "\n" + lines
    return words
