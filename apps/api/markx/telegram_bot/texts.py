"""The bot's own words (D-102), in English and Amharic.

Every reply is in the person's language (Amharic unless they chose English).
A reply names only what the person may already see in MarkX: an order's code,
its state, how many items it has, the names of the products ordered (F-26,
decided by the founder; D-104) and how long is left to answer; for offers,
the store's own public listing (product, price, stock). Never a buyer's name,
phone number, address or handover code, and never an order's prices.

`{…}` fields are filled by `say` with values the bot made itself (codes,
counts, minutes, offer references) or with the store's own product names,
made into one short line of plain text by `telegram_bot.products`; never
with text a buyer typed.
"""

from __future__ import annotations

from typing import Any

TEXTS: dict[str, dict[str, str]] = {
    # -- general ---------------------------------------------------------------------
    "help": {
        "en": "MarkX seller bot. Commands:\n"
        "/orders – orders waiting for you, with Accept, Decline, Ready and Sent buttons\n"
        "/offers – your listings and their references\n"
        "/price REF AMOUNT – a new price in birr, for example /price 4F2A9C 12500\n"
        "/stock REF COUNT – how many are in the shop now, for example /stock 4F2A9C 3\n"
        "/checkin – all your prices and stock are still right\n"
        "/away – we are away until a day that you choose, or we are back\n"
        "/help – this list",
        "am": (
            "የማርክኤክስ የሻጭ ቦት። የሚጽፏቸው ቃላት፦\n"
            "/orders – እርስዎን የሚጠብቁ ትዕዛዞች፣ ከ«ተቀበል»፣ «አትቀበል»፣ «ዝግጁ» እና «ተልኳል» ቁልፎች ጋር\n"
            "/offers – ዕቃዎችዎና የዕቃ ኮዶቻቸው\n"
            "/price ኮድ ዋጋ – አዲስ ዋጋ በብር፣ ለምሳሌ /price 4F2A9C 12500\n"
            "/stock ኮድ ብዛት – አሁን በሱቁ ያለው ብዛት፣ ለምሳሌ /stock 4F2A9C 3\n"
            "/checkin – ዋጋዎችዎና የዕቃ ብዛቶችዎ ሁሉ አሁንም ትክክል ናቸው\n"
            "/away – እስከመረጡት ቀን ድረስ ለጊዜው ዝግ ነን፣ ወይም ተመልሰናል\n"
            "/help – ይህ ዝርዝር"
        ),
    },
    "not_a_seller": {
        "en": "Your MarkX account does not handle a store's orders or listings, so there is "
        "nothing for you here yet.",
        "am": "የማርክኤክስ መለያዎ የሱቅ ትዕዛዞችን ወይም ዕቃዎችን አያስተዳድርም፤ ስለዚህ እዚህ ለእርስዎ ገና ምንም የለም።",
    },
    "failed": {
        "en": "MarkX could not do that. Open MarkX to see why.",
        "am": "ማርክኤክስ ይህን ማድረግ አልቻለም። ምክንያቱን በማርክኤክስ ይመልከቱ።",
    },
    # -- an order without an account, kept in this Telegram (D-167) ----------------------
    "kept_here": {
        "en": "MarkX: your order {code} is kept in this Telegram. The button opens it, with your "
        "handover code once the goods are packed. What becomes of it you hear here. Do not "
        "pass this message on: whoever has the link can see the order, cancel it, and settle a "
        "problem with it in your name.",
        "am": (
            "ማርክኤክስ፦ ትዕዛዝዎ {code} በዚህ ቴሌግራም ውስጥ ተቀምጧል። ቁልፉ ትዕዛዙን ይከፍታል፤ ዕቃው ከታሸገ በኋላ የማስረከቢያ ኮዱም "
            "እዚያ አለ። ትዕዛዙ የት እንደደረሰ እዚህ ይነገርዎታል። ይህን መልዕክት ለማንም አያስተላልፉ፦ ሊንኩ ያለው ሰው ትዕዛዙን ማየት፣ "
            "መሰረዝ፣ እንዲሁም ችግር ካለ በእርስዎ ስም መስማማት ይችላል።"
        ),
    },
    "kept_stopped": {
        "en": "MarkX: you hear nothing more of order {code}. The button still opens it.",
        "am": "ማርክኤክስ፦ ስለ ትዕዛዝ {code} ከእንግዲህ አይነገርዎትም። ቁልፉ ግን አሁንም ይከፍተዋል።",
    },
    "kept_again": {
        "en": "MarkX: you hear again here what becomes of order {code}.",
        "am": "ማርክኤክስ፦ ትዕዛዝ {code} የት እንደደረሰ እንደገና እዚህ ይነገርዎታል።",
    },
    "kept_too_old": {
        "en": "MarkX: this link does not work any more. Open the page of your order and press “In "
        "my Telegram” once more.",
        "am": "ማርክኤክስ፦ ይህ ሊንክ ከእንግዲህ አይሠራም። የትዕዛዝዎን ገጽ ከፍተው «በቴሌግራሜ ውስጥ»ን እንደገና ይጫኑ።",
    },
    "kept_elsewhere": {
        "en": "MarkX: this order is kept in another Telegram already. Whoever ordered can change "
        "that, on the page where they placed the order.",
        "am": "ማርክኤክስ፦ ይህ ትዕዛዝ አስቀድሞ በሌላ ቴሌግራም ውስጥ ተቀምጧል። ይህን መቀየር የሚችለው ያዘዘው ሰው ነው፤ ትዕዛዙን ባዘዘበት ገጽ ላይ።",
    },
    "kept_list": {
        "en": "MarkX: the orders without an account that are kept in this Telegram.",
        "am": "ማርክኤክስ፦ በዚህ ቴሌግራም ውስጥ የተቀመጡ፣ ያለ መለያ የታዘዙ ትዕዛዞች።",
    },
    "kept_none": {
        "en": "MarkX: no order without an account is kept in this Telegram. To keep one, press “In "
        "my Telegram” on the page after the order. Did you choose email? Then “I lost my order” on "
        "MarkX sends you the link again.",
        "am": "ማርክኤክስ፦ በዚህ ቴሌግራም ውስጥ ያለ መለያ የታዘዘ ትዕዛዝ አልተቀመጠም። ለማስቀመጥ ከትዕዛዙ በኋላ በሚመጣው ገጽ ላይ «በቴሌግራሜ "
        "ውስጥ»ን ይጫኑ። ኢሜይል መርጠው ነበር? እንግዲያው በማርክኤክስ ላይ «ትዕዛዜ ጠፋብኝ» ሊንኩን እንደገና ይልክልዎታል።",
    },
    "btn_kept_open": {"en": "Open order {code}", "am": "ትዕዛዝ {code}ን ክፈት"},
    "btn_kept_stop": {"en": "Tell me nothing more of it", "am": "ስለእሱ ከእንግዲህ አትንገሩኝ"},
    "btn_kept_again": {"en": "Tell me again", "am": "እንደገና ንገሩኝ"},
    "btn_kept_all": {"en": "My orders without an account", "am": "ያለ መለያ ያዘዝኳቸው"},
    # -- "We are away" (D-171) ---------------------------------------------------------
    "away_which": {"en": "Which shop is away?", "am": "ለጊዜው የሚዘጋው የትኛው ሱቅ ነው?"},
    "away_back_on_when": {
        "en": "{shop}: on which day are you back? Until then buyers see your goods with that day, "
        "and cannot order them. Orders that you have accepted go on.",
        "am": (
            "{shop}፦ በየትኛው ቀን ይመለሳሉ? እስከዚያ ድረስ ገዢዎች ዕቃዎችዎን ሱቅዎ የሚከፈትበት ቀን ተጽፎባቸው ያያሉ፣ ማዘዝ ግን "
            "አይችሉም። የተቀበሏቸው ትዕዛዞች ይቀጥላሉ።"
        ),
    },
    "away_other_day": {
        "en": "Choose another day, or press “We are back”.",
        "am": "ሌላ ቀን ይምረጡ፣ ወይም «ተመልሰናል»ን ይጫኑ።",
    },
    "away_orders_first": {
        "en": "{count} order(s) still wait for your answer. Answer them first, then say that you are "
        "away.",
        "am": "{count} ትዕዛዝ(ዞች) አሁንም መልስዎን ይጠብቃሉ። መጀመሪያ ለእነሱ መልስ ይስጡ፣ ከዚያ ለጊዜው ዝግ መሆንዎን ይናገሩ።",
    },
    "away_now": {
        "en": "✅ {shop} is away. It is back on {day}, by itself. Are you back earlier? One press "
        "is enough.",
        "am": "✅ {shop} ለጊዜው ዝግ ነው። {day} በራሱ እንደገና ይከፈታል። ቀደም ብለው ከተመለሱ አንድ ጊዜ መጫን ይበቃል።",
    },
    "away_by_markx": {
        "en": "{shop} is away, because orders passed without an answer. Buyers can order again as "
        "soon as you press “We are back”.",
        "am": "ትዕዛዞች ያለ መልስ ስላለፉ {shop} ለጊዜው ዝግ ተብሎ ተመዝግቧል። «ተመልሰናል»ን እንደተጫኑ ገዢዎች እንደገና ማዘዝ ይችላሉ።",
    },
    "away_is_back": {
        "en": "✅ {shop} is back. Buyers can order again. Are your prices and stock still right?",
        "am": "✅ {shop} ተመልሷል። ገዢዎች እንደገና ማዘዝ ይችላሉ። ዋጋዎችዎና የዕቃ ብዛቶችዎ አሁንም ትክክል ናቸው?",
    },
    "btn_we_are_open": {"en": "✅ We are open", "am": "✅ ክፍት ነን"},
    "open_on_rest_day": {
        "en": "✅ {shop} is open on {day}. Buyers can order as on any other day.",
        "am": "✅ {shop} {day} ክፍት ነው። ገዢዎች እንደ ማንኛውም ቀን ማዘዝ ይችላሉ።",
    },
    "btn_away_again": {"en": "All answered: we are away", "am": "ሁሉም መልስ አገኙ፦ ለጊዜው ዝግ ነን"},
    "btn_we_are_back": {"en": "✅ We are back", "am": "✅ ተመልሰናል"},
    "btn_hours": {"en": "Opening hours and other days", "am": "የሥራ ሰዓትና ሌሎች ቀናት"},
    # -- a question answered by a reply (D-172) ----------------------------------------
    "question_answered": {
        "en": "✅ Your answer went to the buyer, and stands on the product's page. To correct it, "
        "open your questions.",
        "am": "✅ መልስዎ ለገዢው ደርሷል፤ በምርቱ ገጽ ላይም ይታያል። ለማስተካከል ጥያቄዎችዎን ይክፈቱ።",
    },
    "question_answered_private": {
        "en": "✅ Your answer went to the buyer, and only they read it. To correct it, open your "
        "questions.",
        "am": "✅ መልስዎ ለገዢው ደርሷል፤ የሚያነቡት እርሳቸው ብቻ ናቸው። ለማስተካከል ጥያቄዎችዎን ይክፈቱ።",
    },
    "question_too_long": {
        "en": "Your answer is too long: at most {most} signs. Please write it shorter, as a reply "
        "to the same message.",
        "am": "መልስዎ በጣም ረጅም ነው፤ ቢበዛ {most} ፊደላት። እባክዎ አሳጥረው ለዚያው መልዕክት መልስ ይስጡ።",
    },
    "question_not_yours": {
        "en": "Not sent: you do not answer for this shop any more.",
        "am": "አልተላከም፦ ከእንግዲህ ይህን ሱቅ ወክለው መልስ መስጠት አይችሉም።",
    },
    "question_in_words": {
        "en": "Not sent: please answer in words, as a reply to the same message. A voice message, a "
        "photo or a file does not reach the buyer.",
        "am": "አልተላከም፦ እባክዎ ለዚያው መልዕክት በጽሑፍ መልስ ይስጡ። የድምፅ መልዕክት፣ ፎቶ ወይም ፋይል ለገዢው አይደርስም።",
    },
    "btn_questions": {"en": "Open the questions", "am": "ጥያቄዎቹን ክፈት"},
    "err_question_leads_elsewhere": {
        "en": "Not sent: your answer has a phone number, a website or a name in a messenger. Please "
        "reply again without it. The buyer sees your number after you accept the order.",
        "am": (
            "አልተላከም፦ መልስዎ ስልክ ቁጥር፣ ድረ-ገጽ ወይም በመልዕክት መተግበሪያ ላይ የሚጠቀሙበት ስም አለበት። እባክዎ ያለእሱ እንደገና "
            "መልስ ይስጡ። እርስዎ ትዕዛዙን ከተቀበሉ በኋላ ገዢው ስልክ ቁጥርዎን ያያሉ።"
        ),
    },
    "err_restricted_goods": {
        "en": "Not sent: your answer names something that is never sold on MarkX.",
        "am": "አልተላከም፦ መልስዎ በማርክኤክስ ላይ ፈጽሞ የማይሸጥ ነገር ይጠቅሳል።",
    },
    "err_question_answered": {
        "en": "This question already has an answer. To correct it, open your questions.",
        "am": "ለዚህ ጥያቄ አስቀድሞ መልስ ተሰጥቷል። ለማስተካከል ጥያቄዎችዎን ይክፈቱ።",
    },
    "err_question_not_found": {
        "en": "This question is not there any more.",
        "am": "ይህ ጥያቄ ከእንግዲህ የለም።",
    },
    # -- the order inbox (S-07) --------------------------------------------------------
    "inbox_title": {
        "en": "Orders waiting for you:",
        "am": "እርስዎን የሚጠብቁ ትዕዛዞች፦",
    },
    "inbox_empty": {
        "en": "No order is waiting for you. New orders arrive here with Accept and Decline "
        "buttons.",
        "am": "እርስዎን የሚጠብቅ ትዕዛዝ የለም። አዲስ ትዕዛዞች ከ«ተቀበል» እና «አትቀበል» ቁልፎች ጋር እዚህ ይደርሳሉ።",
    },
    "inbox_more": {
        "en": "…and {more} more. Open MarkX to see them all.",
        "am": "…እና ሌሎች {more}። ሁሉንም በማርክኤክስ ይመልከቱ።",
    },
    "order_line": {
        "en": "{code}: {state}, {items} item(s)",
        "am": "{code}፦ {state}፣ {items} ዕቃ",
    },
    # The products ordered (F-26, D-104), on the line under the order.
    "order_products": {
        "en": "   Products: {products}",
        "am": "   ምርቶች፦ {products}",
    },
    "products_more": {
        "en": "{names} and {more} more",
        "am": "{names} እና ሌሎች {more}",
    },
    "minutes_left": {
        "en": "{minutes} min left to answer",
        "am": "መልስ ለመስጠት {minutes} ደቂቃ ቀርቷል",
    },
    "choose_reason": {
        "en": "Why can you not fill order {code}? The buyer is told and shown other offers.",
        "am": "ትዕዛዝ {code}ን ለምን ማሟላት አይችሉም? ገዢው ይነገራቸዋል፤ ሌሎች አቅርቦቶችም ይታያቸዋል።",
    },
    "done_accepted": {"en": "✅ You accepted order {code}.", "am": "✅ ትዕዛዝ {code}ን ተቀብለዋል።"},
    "done_declined": {"en": "You declined order {code}.", "am": "ትዕዛዝ {code}ን አልተቀበሉም።"},
    "done_ready": {
        "en": "✅ Order {code} is marked packed and ready.",
        "am": "✅ ትዕዛዝ {code} ታሽጎ ዝግጁ መሆኑ ተመዝግቧል።",
    },
    "done_sent": {
        "en": "✅ Order {code} is marked on its way.",
        "am": "✅ ትዕዛዝ {code} መላኩ ተመዝግቧል።",
    },
    # Only when the message for the rider really follows (D-161).
    "done_sent_with_link": {
        "en": "✅ Order {code} is marked on its way. The next message is for the rider: forward it. "
        "Its link shows where the parcel goes, so send it to nobody else.",
        "am": "✅ ትዕዛዝ {code} መላኩ ተመዝግቧል። የሚቀጥለው መልዕክት ለሞተረኛው ነው፤ ያስተላልፉለት። ሊንኩ ዕቃው የት እንደሚደርስ "
        "ያሳያል፤ ስለዚህ ለሌላ ሰው አይላኩት።",
    },
    "handover_on_web": {
        "en": "Enter the buyer's handover code in MarkX when you hand the order over. "
        "Never type it here.",
        "am": "ትዕዛዙን ሲያስረክቡ የገዢውን የማስረከቢያ ኮድ በማርክኤክስ ያስገቡ። እዚህ ፈጽሞ አይጻፉት።",
    },
    # -- buttons -----------------------------------------------------------------------
    "btn_accept": {"en": "✅ Accept", "am": "✅ ተቀበል"},
    "btn_decline": {"en": "✖ Decline", "am": "✖ አትቀበል"},
    "btn_ready": {"en": "📦 Packed and ready", "am": "📦 ታሽጓል፣ ዝግጁ ነው"},
    "btn_sent": {"en": "🛵 On its way", "am": "🛵 ተልኳል"},
    # A parcel that goes out once more (D-164). The rider's name does not stand in Telegram.
    "btn_sent_same": {"en": "🛵 On its way, with the same rider", "am": "🛵 ተልኳል፣ በዚያው ሞተረኛ"},
    # Goods for another town, or by bus (D-180): with whom, the number and the day are written there.
    "btn_sent_on_web": {"en": "🚌 On its way: say with whom", "am": "🚌 ተልኳል፦ በማን እንደሆነ ይጻፉ"},
    "btn_inbox": {"en": "📥 Orders waiting", "am": "📥 የሚጠብቁ ትዕዛዞች"},
    "btn_open": {"en": "Open in MarkX", "am": "በማርክኤክስ ክፈት"},
    "btn_bill": {"en": "Open the bill", "am": "የሂሳብ መጠየቂያውን ክፈት"},
    "btn_back": {"en": "‹ Back", "am": "‹ ተመለስ"},
    "btn_checkin": {"en": "✔ All still right", "am": "✔ ሁሉም አሁንም ትክክል ነው"},
    # Under a price reminder (D-139): the same button in full words.
    "btn_checkin_prices": {
        "en": "✔ All my prices and stock are still right",
        "am": "✔ ሁሉም ዋጋዎቼና የዕቃ ብዛቶቼ አሁንም ትክክል ናቸው",
    },
    "btn_staff": {"en": "Open the staff area", "am": "የሰራተኞችን ክፍል ክፈት"},
    "btn_order": {"en": "Open {code}", "am": "{code}ን ክፈት"},
    "btn_all_orders": {"en": "All orders", "am": "ሁሉም ትዕዛዞች"},
    "btn_offers": {"en": "Open my products", "am": "ምርቶቼን ክፈት"},
    # The decline reasons a button can give (PROVISIONAL P-102-2). Stored on the
    # order in the seller's language, as a reason typed on the website is.
    "reason_0": {"en": "Out of stock", "am": "ዕቃው አልቋል"},
    "reason_1": {"en": "The price has changed", "am": "ዋጋው ተቀይሯል"},
    "reason_2": {
        "en": "Cannot deliver to this area in time",
        "am": "ወደዚህ አካባቢ በጊዜው ማድረስ አይቻልም",
    },
    # -- order states, as the seller reads them ----------------------------------------
    "state_placed": {"en": "waiting for your answer", "am": "መልስዎን እየጠበቀ"},
    "state_confirmed": {"en": "accepted, to pack", "am": "ተቀብለዋል፣ መታሸግ አለበት"},
    "state_paid": {"en": "paid, to pack", "am": "ተከፍሏል፣ መታሸግ አለበት"},
    "state_ready": {"en": "packed, to send", "am": "ታሽጓል፣ መላክ አለበት"},
    "state_ready_collection": {
        "en": "packed, waiting for the buyer to collect",
        "am": "ታሽጓል፣ ገዢው እስኪወስድ እየጠበቀ",
    },
    "state_out_for_delivery": {"en": "on its way", "am": "በመንገድ ላይ"},
    "state_delivery_failed": {
        "en": "delivery failed, to send again",
        "am": "ማድረስ አልተሳካም፣ እንደገና መላክ",
    },
    "state_delivered": {"en": "delivered", "am": "ደርሷል"},
    "state_completed": {"en": "completed", "am": "ተጠናቋል"},
    "state_declined": {"en": "declined", "am": "አልተቀበሉትም"},
    "state_expired": {"en": "expired, not answered in time", "am": "በጊዜው መልስ ስላላገኘ ጊዜው አልፏል"},
    "state_cancelled": {"en": "cancelled", "am": "ተሰርዟል"},
    "state_returned": {"en": "returned to the shop", "am": "ወደ ሱቁ ተመልሷል"},
    "state_disputed": {"en": "problem reported", "am": "ችግር ተነግሯል"},
    "state_refunded": {"en": "refunded", "am": "ገንዘቡ ተመልሷል"},
    # -- listings (S-24) ---------------------------------------------------------------
    "offers_title": {
        "en": "Your listings (REF, product, price, stock):",
        "am": "ዕቃዎችዎ (የዕቃ ኮድ፣ ምርት፣ ዋጋ፣ ብዛት)፦",
    },
    "offers_empty": {"en": "You have no listings yet.", "am": "እስካሁን ለሽያጭ ያቀረቡት ዕቃ የለም።"},
    "offer_line": {
        "en": "{ref} {name}: ETB {price}, {on_hand} in the shop, {available} free to sell{flag}",
        "am": "{ref} {name}፦ {price} ብር፣ በሱቁ {on_hand}፣ ሊሸጥ የሚችል {available}{flag}",
    },
    "offer_line_uncounted": {
        "en": "{ref} {name}: ETB {price}{flag}",
        "am": "{ref} {name}፦ {price} ብር{flag}",
    },
    "flag_stale": {"en": " (price to confirm)", "am": " (ዋጋው መረጋገጥ አለበት)"},
    "flag_paused": {"en": " (paused)", "am": " (ቆሟል)"},
    "price_set": {
        "en": "✅ {ref}: the price is now ETB {price}.",
        "am": "✅ {ref}፦ ዋጋው አሁን {price} ብር ነው።",
    },
    "stock_set": {
        "en": "✅ {ref}: {on_hand} in the shop, {kept} of them kept for orders, {available} free to sell.",
        "am": "✅ {ref}፦ በሱቁ {on_hand}፣ ከእነሱ ለትዕዛዝ የተቀመጡ {kept}፣ ሊሸጥ የሚችል {available}።",
    },
    "checked_in": {
        "en": "✅ Thank you: {count} listing(s) confirmed as still right today.",
        "am": "✅ እናመሰግናለን፦ {count} ዕቃ(ዎች) ዛሬም ትክክል መሆናቸው ተረጋግጧል።",
    },
    "price_unclear": {
        "en": "I could not read that price, so nothing has changed. Write it like 1500, 1,500 or "
        "1500.50, for example: /price 4F2A9C 1500",
        "am": "ዋጋውን ማንበብ አልቻልኩም፤ ስለዚህ ምንም አልተለወጠም። እንደ 1500፣ 1,500 ወይም 1500.50 አድርገው ይጻፉ፤ ለምሳሌ፦ "
        "/price 4F2A9C 1500",
    },
    "usage_price": {
        "en": "Send it like this: /price 4F2A9C 12500 (the REF from /offers, then birr).",
        "am": "እንዲህ ይላኩ፦ /price 4F2A9C 12500 (ከ/offers ያገኙት የዕቃ ኮድ፣ ከዚያ ብር)።",
    },
    "usage_stock": {
        "en": "Send it like this: /stock 4F2A9C 3 (the REF from /offers, then the count).",
        "am": "እንዲህ ይላኩ፦ /stock 4F2A9C 3 (ከ/offers ያገኙት የዕቃ ኮድ፣ ከዚያ ብዛቱ)።",
    },
    "offer_unknown": {
        "en": "No listing of yours has that REF. Send /offers to see them.",
        "am": "ያ የዕቃ ኮድ ያለው ዕቃ የለዎትም። ለማየት /offers ይላኩ።",
    },
    # -- why something was refused (the same rules as the website) --------------------
    "err_order_not_found": {"en": "That order was not found.", "am": "ያ ትዕዛዝ አልተገኘም።"},
    "err_permission_denied": {
        "en": "Your role in this store does not allow this.",
        "am": "በዚህ ሱቅ ያለዎት ሚና ይህን አይፈቅድም።",
    },
    "err_seller_closed": {"en": "This store is closed.", "am": "ይህ ሱቅ ተዘግቷል።"},
    "err_seller_not_active": {
        "en": "Your store must be approved and active to do this.",
        "am": "ይህን ለማድረግ ሱቅዎ የጸደቀና ንቁ መሆን አለበት።",
    },
    "err_where_to_pay_missing": {
        "en": "Order {code} is for a digital product. The shop’s owner must first write where "
        "buyers pay: MarkX, Seller centre, “Where buyers pay you”.",
        "am": "ትዕዛዝ {code} የዲጂታል ዕቃ ነው። የሱቁ ባለቤት መጀመሪያ ገዢዎች የት እንደሚከፍሉ መጻፍ አለባቸው፦ ማርክኤክስ፣ "
        "የሻጭ ማዕከል፣ «ገዢዎች የሚከፍሉዎት ቦታ»።",
    },
    "err_order_not_awaiting_response": {
        "en": "Order {code} is no longer waiting for your answer.",
        "am": "ትዕዛዝ {code} ከእንግዲህ መልስዎን አይጠብቅም።",
    },
    "err_response_window_closed": {
        "en": "The time to answer order {code} has passed.",
        "am": "ለትዕዛዝ {code} መልስ ለመስጠት የነበረው ጊዜ አልፏል።",
    },
    "err_order_move_not_allowed": {
        "en": "Order {code} cannot do that now.",
        "am": "ትዕዛዝ {code} አሁን ይህን ማድረግ አይችልም።",
    },
    "err_collection_order": {
        "en": "The buyer collects order {code} at the shop: enter their handover code in MarkX.",
        "am": "ገዢው ትዕዛዝ {code}ን ከሱቁ ይወስዳሉ፤ የማስረከቢያ ኮዳቸውን በማርክኤክስ ያስገቡ።",
    },
    "err_way_details_missing": {
        "en": "Order {code} goes to another town. Open it in MarkX and write with whom it goes, a "
        "number to call and the day on which it should arrive. The buyer is waiting for this.",
        "am": "ትዕዛዝ {code} ወደ ሌላ ከተማ ይሄዳል። በማርክኤክስ ይክፈቱትና በማን እንደሚሄድ፣ የሚደወልበትን ቁጥርና መድረስ ያለበትን ቀን "
        "ይጻፉ። ገዢው ይህን ይጠብቃል።",
    },
    "err_away_day_out_of_range": {
        "en": "That day is too near or too far. Choose another one.",
        "am": "ያ ቀን በጣም ቅርብ ወይም በጣም ሩቅ ነው። ሌላ ይምረጡ።",
    },
    "err_price_invalid": {"en": "Enter a price above zero.", "am": "ከዜሮ በላይ ዋጋ ያስገቡ።"},
    "err_stock_invalid": {
        "en": "Enter a stock count from 0 upward.",
        "am": "ከ0 ጀምሮ ያለ ብዛት ያስገቡ።",
    },
    "err_stock_below_reserved": {
        "en": "Some units are held for open orders; stock cannot go below that.",
        "am": "አንዳንድ ዕቃዎች ገና ላልተጠናቀቁ ትዕዛዞች ተይዘዋል፤ ብዛቱ ከዚያ በታች ሊሆን አይችልም።",
    },
    "stock_kept": {
        "en": "Not changed: {kept} of these are kept in the shop for open orders. Count the packed ones "
        "too. If one of these orders is gone, open it and say so:",
        "am": (
            "አልተቀየረም፦ ከእነዚህ {kept} ገና ላልተጠናቀቁ ትዕዛዞች በሱቁ ተቀምጠዋል። የታሸጉትንም ይቁጠሩ። ከእነዚህ ትዕዛዞች አንዱ "
            "ከሄደ ከፍተው ይመዝግቡ፦"
        ),
    },
    "err_offer_removed": {
        "en": "That listing was removed. Create it again in MarkX to relist.",
        "am": "ያ ዕቃ ተወግዷል። እንደገና ለሽያጭ ለማቅረብ በማርክኤክስ እንደ አዲስ ይፍጠሩት።",
    },
    "err_offer_not_found": {"en": "That listing was not found.", "am": "ያ ዕቃ አልተገኘም።"},
}

# The reason codes the website's services raise that the bot explains in its
# own words; anything else is "failed" (open MarkX to see why).
ERROR_TEXTS = frozenset(key[4:] for key in TEXTS if key.startswith("err_"))
# NotFound for a store answers like a missing order: never "not your store".
ERROR_ALIASES = {"seller_not_found": "order_not_found"}
DECLINE_REASONS = ("reason_0", "reason_1", "reason_2")


def lang_of(language: str | None) -> str:
    return "en" if language == "en" else "am"


def say(key: str, language: str | None, **values: Any) -> str:
    """One text in one language, with the bot's own values filled in."""
    words = TEXTS[key][lang_of(language)]
    return words.format(**values) if values else words


def error_text(code: str, language: str | None, order_code: str | None = None) -> str:
    code = ERROR_ALIASES.get(code, code)
    if code not in ERROR_TEXTS:
        return say("failed", language)
    return say(f"err_{code}", language, code=order_code or "")
