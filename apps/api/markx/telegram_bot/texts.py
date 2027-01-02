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

from markx.core.brand import named

TEXTS: dict[str, dict[str, str]] = named(
    {
        # -- general ---------------------------------------------------------------------
        "help": {
            "en": "[[brand]] seller bot. Commands:\n"
            "/orders – orders waiting for you, with Accept, Decline, Ready and Sent buttons\n"
            "/offers – your listings and their references\n"
            "/price REF AMOUNT – a new price in birr, for example /price 4F2A9C 12500\n"
            "/stock REF COUNT – how many are in the shop now, for example /stock 4F2A9C 3; of a product "
            "in sizes /stock 4F2A9C 41=3, 42=0\n"
            "/checkin – all your prices and stock are still right\n"
            "/away – we are away until a day that you choose, or we are back\n"
            "Pass on posts of your own channel to this chat, also many at once: they become drafts of "
            "your products\n"
            "/help – this list",
            "am": (
                "የ[[brand:am]] የሻጭ ቦት። የሚጽፏቸው ቃላት፦\n"
                "/orders – እርስዎን የሚጠብቁ ትዕዛዞች፣ ከ«ተቀበል»፣ «አትቀበል»፣ «ዝግጁ» እና «ተልኳል» ቁልፎች ጋር\n"
                "/offers – ዕቃዎችዎና የዕቃ ኮዶቻቸው\n"
                "/price ኮድ ዋጋ – አዲስ ዋጋ በብር፣ ለምሳሌ /price 4F2A9C 12500\n"
                "/stock ኮድ ብዛት – አሁን በሱቁ ያለው ብዛት፣ ለምሳሌ /stock 4F2A9C 3፤ በመጠን ለሚመጣ ዕቃ /stock 4F2A9C 41=3, 42=0\n"
                "/checkin – ዋጋዎችዎና የዕቃ ብዛቶችዎ ሁሉ አሁንም ትክክል ናቸው\n"
                "/away – እስከመረጡት ቀን ድረስ ለጊዜው ዝግ ነን፣ ወይም ተመልሰናል\n"
                "የራስዎን ቻናል ፖስቶች ወደዚህ ያስተላልፉ (Forward)፣ ብዙዎችን በአንድ ጊዜም ቢሆን፦ የምርቶችዎ ረቂቆች ይሆናሉ\n"
                "/help – ይህ ዝርዝር"
            ),
        },
        # Whoever has no shop (D-200): what a buyer needs, and nothing of a shop's commands.
        "help_buyer": {
            "en": "Here [[brand]] tells you the news of your orders: when the shop answers, when your goods "
            "are on their way, or when you can pick them up.\n"
            "You search and order on the website. When a shop has accepted, its phone number stands on "
            "the page of the order.",
            "am": (
                "[[brand:am]] የትዕዛዞችዎን ዜና እዚህ ይነግርዎታል፦ ሱቁ መልስ ሲሰጥ፣ ዕቃዎ በመንገድ ላይ ሲሆን፣ ወይም ከሱቁ "
                "መውሰድ ሲችሉ።\n"
                "ዕቃ የሚፈልጉትና የሚያዝዙት በድረ-ገጹ ላይ ነው። ሱቅ ትዕዛዝዎን ሲቀበል ስልክ ቁጥሩ በትዕዛዙ ገጽ ላይ ይገኛል።"
            ),
        },
        "btn_my_orders": {"en": "My orders", "am": "ትዕዛዞቼ"},
        "btn_start": {"en": "Open [[brand]]", "am": "[[brand:am]]ን ክፈት"},
        "btn_search": {"en": "Find something", "am": "ዕቃ ፈልግ"},
        "btn_help": {"en": "Help", "am": "እርዳታ"},
        "not_a_seller": {
            "en": "Your [[brand]] account does not handle a shop's orders, so none stand here. Your own "
            "orders are behind “My orders”.",
            "am": "የ[[brand:am]] መለያዎ የሱቅ ትዕዛዞችን አያስተዳድርም፤ ስለዚህ እዚህ የሱቅ ትዕዛዝ የለም። "
            "የራስዎን ትዕዛዞች «ትዕዛዞቼ» በሚለው ቁልፍ ያገኛሉ።",
        },
        "failed": {
            "en": "[[brand]] could not do that. Open [[brand]] to see why.",
            "am": "[[brand:am]] ይህን ማድረግ አልቻለም። ምክንያቱን በ[[brand:am]] ይመልከቱ።",
        },
        # -- an order without an account, kept in this Telegram (D-167) ----------------------
        "kept_here": {
            "en": "[[brand]]: your order {code} is kept in this Telegram. The button opens it, with your "
            "handover code once the goods are packed. What becomes of it you hear here. Do not "
            "pass this message on: whoever has the link can see the order, cancel it, and settle a "
            "problem with it in your name.",
            "am": (
                "[[brand:am]]፦ ትዕዛዝዎ {code} በዚህ ቴሌግራም ውስጥ ተቀምጧል። ቁልፉ ትዕዛዙን ይከፍታል፤ ዕቃው ከታሸገ በኋላ የማስረከቢያ ኮዱም "
                "እዚያ አለ። ትዕዛዙ የት እንደደረሰ እዚህ ይነገርዎታል። ይህን መልዕክት ለማንም አያስተላልፉ፦ ሊንኩ ያለው ሰው ትዕዛዙን ማየት፣ "
                "መሰረዝ፣ እንዲሁም ችግር ካለ በእርስዎ ስም መስማማት ይችላል።"
            ),
        },
        "kept_stopped": {
            "en": "[[brand]]: you hear nothing more of order {code}. The button still opens it.",
            "am": "[[brand:am]]፦ ስለ ትዕዛዝ {code} ከእንግዲህ አይነገርዎትም። ቁልፉ ግን አሁንም ይከፍተዋል።",
        },
        "kept_again": {
            "en": "[[brand]]: you hear again here what becomes of order {code}.",
            "am": "[[brand:am]]፦ ትዕዛዝ {code} የት እንደደረሰ እንደገና እዚህ ይነገርዎታል።",
        },
        "kept_too_old": {
            "en": "[[brand]]: this link does not work any more. Open the page of your order and press “In "
            "my Telegram” once more.",
            "am": "[[brand:am]]፦ ይህ ሊንክ ከእንግዲህ አይሠራም። የትዕዛዝዎን ገጽ ከፍተው «በቴሌግራሜ ውስጥ»ን እንደገና ይጫኑ።",
        },
        "kept_elsewhere": {
            "en": "[[brand]]: this order is kept in another Telegram already. Whoever ordered can change "
            "that, on the page where they placed the order.",
            "am": "[[brand:am]]፦ ይህ ትዕዛዝ አስቀድሞ በሌላ ቴሌግራም ውስጥ ተቀምጧል። ይህን መቀየር የሚችለው ያዘዘው ሰው ነው፤ ትዕዛዙን ባዘዘበት ገጽ ላይ።",
        },
        "kept_list": {
            "en": "[[brand]]: the orders without an account that are kept in this Telegram.",
            "am": "[[brand:am]]፦ በዚህ ቴሌግራም ውስጥ የተቀመጡ፣ ያለ መለያ የታዘዙ ትዕዛዞች።",
        },
        "kept_none": {
            "en": "[[brand]]: no order without an account is kept in this Telegram. To keep one, press “In "
            "my Telegram” on the page after the order. Did you choose email? Then “I lost my order” on "
            "[[brand]] sends you the link again.",
            "am": "[[brand:am]]፦ በዚህ ቴሌግራም ውስጥ ያለ መለያ የታዘዘ ትዕዛዝ አልተቀመጠም። ለማስቀመጥ ከትዕዛዙ በኋላ በሚመጣው ገጽ ላይ «በቴሌግራሜ "
            "ውስጥ»ን ይጫኑ። ኢሜይል መርጠው ነበር? እንግዲያው በ[[brand:am]] ላይ «ትዕዛዜ ጠፋብኝ» ሊንኩን እንደገና ይልክልዎታል።",
        },
        "btn_kept_open": {"en": "Open order {code}", "am": "ትዕዛዝ {code}ን ክፈት"},
        "btn_kept_stop": {"en": "Tell me nothing more of it", "am": "ስለእሱ ከእንግዲህ አትንገሩኝ"},
        "btn_kept_again": {"en": "Tell me again", "am": "እንደገና ንገሩኝ"},
        "btn_kept_all": {"en": "My orders without an account", "am": "ያለ መለያ ያዘዝኳቸው"},
        # -- "We are away" (D-171) ---------------------------------------------------------
        "away_which": {"en": "Which shop is away?", "am": "ለጊዜው የሚዘጋው የትኛው ሱቅ ነው?"},
        "away_until_when": {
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
            "en": "Not sent: your answer names something that is never sold on [[brand]].",
            "am": "አልተላከም፦ መልስዎ በ[[brand:am]] ላይ ፈጽሞ የማይሸጥ ነገር ይጠቅሳል።",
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
            "en": "…and {more} more. Open [[brand]] to see them all.",
            "am": "…እና ሌሎች {more}። ሁሉንም በ[[brand:am]] ይመልከቱ።",
        },
        # A buyer's own orders, also with /orders (D-206).
        "my_orders_title": {"en": "Your orders:", "am": "ትዕዛዞችዎ፦"},
        "my_orders_line": {"en": "{code}, {shop}: {state}", "am": "{code}፣ {shop}፦ {state}"},
        "my_orders_none": {
            "en": "You have no open order. Behind “My orders” are those that have ended.",
            "am": "ክፍት ትዕዛዝ የለዎትም። ያበቁት «ትዕዛዞቼ» በሚለው ቁልፍ ይገኛሉ።",
        },
        "my_orders_more": {
            "en": "…and more. Behind “My orders” are all of them.",
            "am": "…እና ሌሎችም። ሁሉም «ትዕዛዞቼ» በሚለው ቁልፍ ይገኛሉ።",
        },
        "mine_placed": {"en": "waiting for the shop", "am": "ሱቁን በመጠበቅ ላይ"},
        "mine_confirmed": {"en": "confirmed by the shop", "am": "ሱቁ አረጋግጧል"},
        # Something digital comes when it is paid.
        "mine_confirmed_digital": {
            "en": "confirmed; it comes when the shop has your payment",
            "am": "ሱቁ አረጋግጧል፤ ዕቃው የሚመጣው ክፍያዎ ሱቁ ሲደርሰው ነው",
        },
        "mine_paid": {"en": "paid", "am": "ተከፍሏል"},
        "mine_ready": {"en": "ready", "am": "ዝግጁ"},
        "mine_out_for_delivery": {"en": "on the way", "am": "በመንገድ ላይ"},
        "mine_delivery_failed": {"en": "the delivery failed", "am": "ማድረስ አልተሳካም"},
        "mine_delivered": {"en": "delivered", "am": "ደርሷል"},
        "mine_disputed": {"en": "a problem is reported", "am": "ችግር ተገልጿል"},
        "order_line": {
            "en": "{code}: {state}, {items}",
            "am": "{code}፦ {state}፣ {items}",
        },
        "order_items": {
            "en": "{items} item(s)",
            "am": "{items} ዕቃ",
        },
        # The products ordered (F-26, D-104), on the line under the order.
        "order_products": {
            "en": "   Products: {products}",
            "am": "   ምርቶች፦ {products}",
        },
        "call_first": {
            "en": "   ☎️ Nobody has confirmed the buyer's phone number. Call before you pack.",
            "am": "   ☎️ የገዢውን ስልክ ቁጥር ማንም አላረጋገጠም። ከማሸግዎ በፊት ይደውሉ።",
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
            "en": "Enter the buyer's handover code in [[brand]] when you hand the order over. "
            "Never type it here.",
            "am": "ትዕዛዙን ሲያስረክቡ የገዢውን የማስረከቢያ ኮድ በ[[brand:am]] ያስገቡ። እዚህ ፈጽሞ አይጻፉት።",
        },
        # -- buttons -----------------------------------------------------------------------
        "btn_accept": {"en": "✅ Accept", "am": "✅ ተቀበል"},
        "btn_decline": {"en": "✖ Decline", "am": "✖ አትቀበል"},
        # What the shop says that it has done; as a state it is "ታሽጓል" (D-192).
        "btn_ready": {"en": "📦 Packed and ready", "am": "📦 አሽጌያለሁ፣ ዝግጁ ነው"},
        "btn_sent": {"en": "🛵 On its way", "am": "🛵 ተልኳል"},
        # A parcel that goes out once more (D-164). The rider's name does not stand in Telegram.
        "btn_sent_same": {"en": "🛵 On its way, with the same rider", "am": "🛵 ተልኳል፣ በዚያው ሞተረኛ"},
        # Goods for another town, or by bus (D-180): with whom, the number and the day are written there.
        "btn_sent_on_web": {"en": "🚌 On its way: say with whom", "am": "🚌 ተልኳል፦ በማን እንደሆነ ይጻፉ"},
        "btn_inbox": {"en": "📥 Orders waiting", "am": "📥 የሚጠብቁ ትዕዛዞች"},
        "btn_open": {"en": "Open in [[brand]]", "am": "በ[[brand:am]] ክፈት"},
        "btn_bill": {"en": "Open the bill", "am": "የሂሳብ መጠየቂያውን ክፈት"},
        "btn_back": {"en": "‹ Back", "am": "‹ ተመለስ"},
        "btn_checkin": {"en": "✔ All still right", "am": "✔ ሁሉም አሁንም ትክክል ነው"},
        # Under a price reminder (D-139): the same button in full words.
        "btn_checkin_prices": {
            "en": "✔ All my prices and stock are still right",
            "am": "✔ ሁሉም ዋጋዎቼና የዕቃ ብዛቶቼ አሁንም ትክክል ናቸው",
        },
        "btn_staff": {"en": "Open the staff area", "am": "የሰራተኞችን ክፍል ክፈት"},
        # D-190: who took an important step, and the team it was about.
        "btn_who": {"en": "See who it was", "am": "ማን እንደሆነ ተመልከት"},
        "btn_team": {"en": "Open the team", "am": "ቡድኑን ክፈት"},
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
        # The worker ends it in a moment (D-212).
        "state_late": {"en": "the time to answer has passed", "am": "የመልስ ጊዜው አልፏል"},
        "state_confirmed": {"en": "accepted, to pack", "am": "ተቀብለዋል፣ መታሸግ አለበት"},
        "state_waits_for_payment": {
            "en": "accepted, waiting for the buyer's payment",
            "am": "ተቀብለዋል፣ የገዢውን ክፍያ እየጠበቀ",
        },
        "state_says_paid": {
            "en": "the buyer says it is paid: look in your account, and answer in [[brand]]",
            "am": "ገዢው ከፍያለሁ ብለዋል፦ ሂሳብዎን ይመልከቱና በ[[brand:am]] ላይ መልስ ይስጡ",
        },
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
        "state_delivered": {"en": "handed over", "am": "ገዢው ተረክበዋል"},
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
        # For whoever works in many shops (D-192): one press for each.
        "offers_which": {
            "en": "You work in {count} shops. Which one do you want to see?",
            "am": "በ{count} ሱቆች ውስጥ ይሠራሉ። የትኛውን ማየት ይፈልጋሉ?",
        },
        "btn_more_shops": {"en": "More shops ›", "am": "ሌሎች ሱቆች ›"},
        "btn_all_shops": {"en": "‹ All shops", "am": "‹ ሁሉም ሱቆች"},
        "offers_empty": {"en": "You have no listings yet.", "am": "እስካሁን ለሽያጭ ያቀረቡት ዕቃ የለም።"},
        "offer_line": {
            "en": "{ref} {name}: {price}, {on_hand} in the shop, {available} free to sell{flag}",
            "am": "{ref} {name}፦ {price}፣ በሱቁ {on_hand}፣ ሊሸጥ የሚችል {available}{flag}",
        },
        # Some sizes of it cost more (D-209, D-212).
        "offer_price": {"en": "ETB {price}", "am": "{price} ብር"},
        "offer_price_from": {"en": "from ETB {price}", "am": "ከ{price} ብር ጀምሮ"},
        "offer_line_uncounted": {
            "en": "{ref} {name}: {price}{flag}",
            "am": "{ref} {name}፦ {price}{flag}",
        },
        # More than stand in one message (D-195).
        "offers_more": {
            "en": "{shown} of {count}. The next ones: /offers {page}",
            "am": "ከ{count} ውስጥ {shown}። ቀጣዮቹ፦ /offers {page}",
        },
        "offers_page": {"en": "{shown} of {count}.", "am": "ከ{count} ውስጥ {shown}።"},
        "flag_stale": {"en": " (price to confirm)", "am": " (ዋጋው መረጋገጥ አለበት)"},
        "flag_paused": {"en": " (paused)", "am": " (ቆሟል)"},
        # -- the price list for a shop's own channel (S-10, D-188) ----------------------------
        # Under /offers.
        "btn_price_list": {"en": "📋 Price list for my channel", "am": "📋 የዋጋ ዝርዝር ለቻናሌ"},
        "btn_price_list_of": {"en": "📋 Price list: {shop}", "am": "📋 የዋጋ ዝርዝር፦ {shop}"},
        "btn_price_list_more": {
            "en": "Price list: another language, one category",
            "am": "የዋጋ ዝርዝር፦ በሌላ ቋንቋ፣ የአንድ ምድብ",
        },
        "btn_list_am": {"en": "All products, in Amharic", "am": "ሁሉም ምርቶች፣ በአማርኛ"},
        "btn_list_en": {"en": "All products, in English", "am": "ሁሉም ምርቶች፣ በእንግሊዝኛ"},
        # The name of a category says by itself in which language its list comes.
        "btn_list_group": {"en": "{group} ({count})", "am": "{group} ({count})"},
        "list_choose": {
            "en": "The price list of {shop}. Products in it now: {count}. It comes as a message of its "
            "own: forward it to your channel as it is. [[brand]] posts nothing by itself. Which one would "
            "you like?",
            "am": (
                "የ«{shop}» የዋጋ ዝርዝር። አሁን በውስጡ ያሉ ምርቶች፦ {count}። ዝርዝሩ ለብቻው በአንድ መልዕክት ይመጣል፦ እንዳለ ወደ ቻናልዎ "
                "ያስተላልፉት። [[brand:am]] በራሱ ምንም አይለጥፍም። የትኛውን ይፈልጋሉ?"
            ),
        },
        # One message holds so many (D-195).
        "list_too_many": {
            "en": "One message holds {shown} of them. For the other {more}, make a list of one category.",
            "am": "አንድ መልዕክት ከእነሱ {shown}ን ብቻ ይይዛል። ለቀሩት {more} የአንድ ምድብ ዝርዝር ያዘጋጁ።",
        },
        "list_too_many_no_category": {
            "en": "One message holds {shown} of them. The other {more} stand on your shop's page, to which the "
            "end of the list leads.",
            "am": "አንድ መልዕክት ከእነሱ {shown}ን ብቻ ይይዛል። የቀሩት {more} በሱቅዎ ገጽ ላይ አሉ፤ የዝርዝሩ መጨረሻ ወደዚያ ይመራል።",
        },
        "list_choose_category": {
            "en": "A category comes in the language in which its button stands.",
            "am": "የአንድ ምድብ ዝርዝር ቁልፉ በተጻፈበት ቋንቋ ይመጣል።",
        },
        # Another shop may stand first there (P-188-6).
        "list_opens": {
            "en": "The name of a product opens its page. When several shops sell it, all of them stand "
            "there with their prices.",
            "am": "የምርቱ ስም ገጹን ይከፍታል። ምርቱን በርካታ ሱቆች የሚሸጡት ከሆነ ሁሉም ከነዋጋዎቻቸው እዚያ ይታያሉ።",
        },
        "list_left_out": {
            "en": "Left out, and why:",
            "am": "ያልተካተቱ፣ ከነምክንያታቸው፦",
        },
        # The list itself, for buyers.
        "list_title": {"en": "Price list, {day}", "am": "የዋጋ ዝርዝር፣ {day}"},
        "list_used": {"en": "used", "am": "ያገለገለ"},
        "list_refurbished": {"en": "refurbished", "am": "የታደሰ"},
        "list_open_box": {"en": "open box", "am": "ሳጥኑ የተከፈተ"},
        "list_made_to_order": {"en": "made to order", "am": "በትዕዛዝ የሚሠራ"},
        "list_digital": {"en": "digital item", "am": "ዲጂታል ዕቃ"},
        "list_from": {"en": "from {price}", "am": "ከ{price} ጀምሮ"},
        "list_more": {"en": "and {more} more products", "am": "እና ሌሎች {more} ምርቶች"},
        "list_more_one": {"en": "and 1 more product", "am": "እና ሌላ 1 ምርት"},
        "list_link": {"en": "See and order here:", "am": "ለማየትና ለማዘዝ፦"},
        # Why a product is left out, and what to do.
        "left_sold_out": {
            "en": "Sold out. Do you have more? Type how many are in the shop now.",
            "am": "አልቋል። ተጨማሪ አለዎት? አሁን በሱቁ ያለውን ብዛት ያስገቡ።",
        },
        "left_paused": {
            "en": "It is paused. “Resume” puts it back on sale.",
            "am": "ሽያጩ ቆሟል። «ቀጥል» እንደገና ያስጀምረዋል።",
        },
        "left_old_price": {
            "en": "It is off sale, because its price has not been confirmed for a long time. Is it "
            "still right? Then confirm it.",
            "am": "ዋጋው ለረጅም ጊዜ ስላልተረጋገጠ ከሽያጭ ወርዷል። አሁንም ትክክል ነው? እንግዲያው ያረጋግጡት።",
        },
        "left_no_file": {
            "en": "The file or the link that it sells is missing. Add it, and it goes on sale.",
            "am": "የሚሸጠው ፋይል ወይም ሊንክ የለም። ሲጨምሩት ለሽያጭ ይወጣል።",
        },
        "left_nowhere_to_pay": {
            "en": "Buyers pay for it before they get it, and the shop has not said yet where they pay. "
            "Its owner writes it under “Where buyers pay you”; then it stands in the list.",
            "am": "ገዢዎች የሚከፍሉት ዕቃውን ከማግኘታቸው በፊት ነው፤ ሱቁ ግን የት እንደሚከፍሉ ገና አልተናገረም። የሱቁ ባለቤት "
            "«ገዢዎች የሚከፍሉዎት ቦታ» በሚለው ሥር ይጽፈዋል፤ ከዚያ በዝርዝሩ ውስጥ ይገባል።",
        },
        "left_no_photo": {
            "en": "It has no photo that is ready. Add one, or wait a moment if you have just added it.",
            "am": "ዝግጁ የሆነ ፎቶ የለውም። ፎቶ ይጨምሩ፤ አሁን ጨምረው ከሆነ ደግሞ ጥቂት ይጠብቁ።",
        },
        "left_no_photo_markx": {
            "en": "[[brand]] has no photo of this product now. [[brand]] has to add one: contact [[brand]].",
            "am": "[[brand:am]] አሁን የዚህ ምርት ፎቶ የለውም። ፎቶውን መጨመር ያለበት [[brand:am]] ነው፦ [[brand:am]]ን ያነጋግሩ።",
        },
        "left_being_checked": {
            "en": "[[brand]] is still looking at this product. Nothing is to be done.",
            "am": "[[brand:am]] ይህን ምርት ገና እየመረመረ ነው። እርስዎ ማድረግ ያለብዎት ነገር የለም።",
        },
        "left_not_in_catalogue": {
            "en": "[[brand]] has taken this product, or this version of it, out of its catalogue. You can "
            "sell it as your own item.",
            "am": "[[brand:am]] ይህን ምርት፣ ወይም ይህን የምርቱን ዓይነት፣ ከካታሎጉ አውጥቷል። እንደ ራስዎ ዕቃ ሊሸጡት ይችላሉ።",
        },
        "left_taken_down": {
            "en": "[[brand]] took it down. Contact [[brand]].",
            "am": "[[brand:am]] ከገጹ አስወግዶታል። [[brand:am]]ን ያነጋግሩ።",
        },
        "left_only_on_the_site": {
            "en": "A digital item is sold on the site alone, not inside Telegram. So it is not in the "
            "list for Telegram.",
            "am": "ዲጂታል ዕቃ የሚሸጠው በድረ ገጹ ላይ ብቻ ነው፤ በቴሌግራም ውስጥ አይሸጥም። ስለዚህ በቴሌግራም ዝርዝር ውስጥ የለም።",
        },
        "left_other": {
            "en": "Buyers cannot order it at this moment. Make the list again in a little while.",
            "am": "ገዢዎች በዚህ ቅጽበት ማዘዝ አይችሉም። ከጥቂት ጊዜ በኋላ ዝርዝሩን እንደገና ያዘጋጁ።",
        },
        # Why there is no list now.
        "no_list_not_open": {
            "en": "There is no price list yet: buyers see your shop once [[brand]] has approved it.",
            "am": "የዋጋ ዝርዝር ገና የለም፦ ገዢዎች ሱቅዎን የሚያዩት [[brand:am]] ካጸደቀው በኋላ ነው።",
        },
        "no_list_suspended": {
            "en": "There is no price list now: [[brand]] has suspended your shop, and buyers do not see it. "
            "Contact [[brand]].",
            "am": "አሁን የዋጋ ዝርዝር የለም፦ [[brand:am]] ሱቅዎን አግዶታል፤ ገዢዎችም አያዩትም። [[brand:am]]ን ያነጋግሩ።",
        },
        "no_list_bill": {
            "en": "There is no price list now: a bill of [[brand]] is unpaid, so new orders are paused and "
            "nobody can order from you. The list is there again when new orders go on.",
            "am": (
                "አሁን የዋጋ ዝርዝር የለም፦ የ[[brand:am]] የሂሳብ መጠየቂያ ስላልተከፈለ አዳዲስ ትዕዛዞች ቆመዋል፤ ማንም ከእርስዎ ማዘዝ አይችልም። አዳዲስ "
                "ትዕዛዞች ሲቀጥሉ ዝርዝሩ እንደገና ይኖራል።"
            ),
        },
        "no_list_level": {
            "en": "There is no price list now: buyers see your shop once [[brand]] has checked it further.",
            "am": "አሁን የዋጋ ዝርዝር የለም፦ ገዢዎች ሱቅዎን የሚያዩት [[brand:am]] ተጨማሪ ማረጋገጫ ካደረገ በኋላ ነው።",
        },
        "no_list_away": {
            "en": "There is no price list now: your shop is away until {day}, and nobody can order "
            "before. Are you there already? Press “We are back”.",
            "am": (
                "አሁን የዋጋ ዝርዝር የለም፦ ሱቅዎ ለጊዜው ዝግ ነው፤ {day} እንደገና ይከፈታል፣ ከዚያ በፊት ማንም ማዘዝ አይችልም። አሁን ተመልሰዋል? "
                "«ተመልሰናል»ን ይጫኑ።"
            ),
        },
        "no_list_away_by_markx": {
            "en": "There is no price list now: your shop is away, because orders passed without an "
            "answer, and nobody can order. Are you there? Press “We are back”.",
            "am": (
                "አሁን የዋጋ ዝርዝር የለም፦ ትዕዛዞች ያለ መልስ ስላለፉ ሱቅዎ ለጊዜው ዝግ ተብሎ ተመዝግቧል፤ ማንም ማዘዝ አይችልም። አሉ? "
                "«ተመልሰናል»ን ይጫኑ።"
            ),
        },
        "no_list_closed": {
            "en": "There is no price list now: your shop is closed for so long that nobody can order. "
            "Orders are possible again from {when}.",
            "am": "አሁን የዋጋ ዝርዝር የለም፦ ሱቅዎ ለረጅም ጊዜ ዝግ ስለሆነ ማንም ማዘዝ አይችልም። እንደገና ማዘዝ የሚቻለው ከ{when} ጀምሮ ነው።",
        },
        "no_list_closed_long": {
            "en": "There is no price list now: your shop is closed for so long that nobody can order. "
            "Look at your opening hours.",
            "am": "አሁን የዋጋ ዝርዝር የለም፦ ሱቅዎ ለረጅም ጊዜ ዝግ ስለሆነ ማንም ማዘዝ አይችልም። የሥራ ሰዓትዎን ይመልከቱ።",
        },
        "no_list_nothing": {
            "en": "There is no price list now: buyers can order none of your products at the moment.",
            "am": "አሁን የዋጋ ዝርዝር የለም፦ ገዢዎች በአሁኑ ጊዜ ከምርቶችዎ አንዱንም ማዘዝ አይችሉም።",
        },
        "no_list_digital": {
            "en": "There is no price list for Telegram now: what buyers can order from you is digital, and "
            "that is sold on the site alone. Send the link of your shop's page instead.",
            "am": (
                "አሁን ለቴሌግራም የሚሆን የዋጋ ዝርዝር የለም፦ ገዢዎች ከእርስዎ ማዘዝ የሚችሉት ዲጂታል ነው፤ ዲጂታል ዕቃ ደግሞ የሚሸጠው በድረ ገጹ ላይ ብቻ "
                "ነው። በምትኩ የሱቅዎን ገጽ ሊንክ ይላኩ።"
            ),
        },
        "no_list_empty": {
            "en": "There is no price list yet: your shop has no product on sale.",
            "am": "የዋጋ ዝርዝር ገና የለም፦ ሱቅዎ ለሽያጭ ያቀረበው ምርት የለም።",
        },
        "no_list_group": {
            "en": "Buyers can order nothing of this category now. Choose another one, or all products.",
            "am": "ገዢዎች አሁን ከዚህ ምድብ ምንም ማዘዝ አይችሉም። ሌላ ምድብ ወይም ሁሉንም ምርቶች ይምረጡ።",
        },
        "price_set": {
            "en": "✅ {ref}: the price is now {price}.",
            "am": "✅ {ref}፦ ዋጋው አሁን {price} ነው።",
        },
        "stock_set": {
            "en": "✅ {ref}: {on_hand} in the shop, {kept} of them kept for orders, {available} free to sell.",
            "am": "✅ {ref}፦ በሱቁ {on_hand}፣ ከእነሱ ለትዕዛዝ የተቀመጡ {kept}፣ ሊሸጥ የሚችል {available}።",
        },
        # Nobody reads "0 confirmed" (D-200).
        "nothing_to_confirm": {
            "en": "Nothing of yours is on sale now, so there is no price to confirm.",
            "am": "አሁን ለሽያጭ የወጣ ዕቃ ስለሌለዎት የሚረጋገጥ ዋጋ የለም።",
        },
        "checked_in": {
            "en": "✅ Thank you: {count} listing(s) confirmed as still right today.",
            "am": "✅ እናመሰግናለን፦ {count} ዕቃ(ዎች) ዛሬም ትክክል መሆናቸው ተረጋግጧል።",
        },
        # Some sizes of it have a price of their own, and keep it (D-209, D-212).
        "price_kept": {
            "en": "These keep their own price: {which}. Change them in [[brand]].",
            "am": "እነዚህ የራሳቸውን ዋጋ ይይዛሉ፦ {which}። በ[[brand:am]] ይቀይሯቸው።",
        },
        "price_low": {
            "en": "{ref}: the price is {before} now, and {price} is less than half of it. Nothing has "
            "changed yet. Is it meant?",
            "am": "{ref}፦ አሁን ዋጋው {before} ነው፤ {price} ከግማሹ ያነሰ ነው። ገና ምንም አልተለወጠም። እንደዚህ ይሁን?",
        },
        # Pressed later, when the price is another one already.
        "price_moved": {
            "en": "{ref}: the price is {price} by now, so nothing has changed.",
            "am": "{ref}፦ ዋጋው አሁን {price} ሆኗል፤ ስለዚህ ምንም አልተለወጠም።",
        },
        "btn_price_low": {"en": "Yes, {price}", "am": "አዎ፣ {price}"},
        # After "Out of stock" (D-212): the pieces themselves are still for sale.
        "still_for_sale": {
            "en": "It is still for sale. Is no more of it left? Press it, and nobody can order it any more.",
            "am": "አሁንም ለሽያጭ ነው። ሌላ የለዎትም? ይጫኑት፤ ከዚያ ማንም ማዘዝ አይችልም።",
        },
        "btn_none_left": {"en": "None left: {name}", "am": "አልቋል፦ {name}"},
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
        # A product in several sizes or colours (D-209).
        "btn_sizes": {"en": "🔢 {name}: how many of each", "am": "🔢 {name}፦ ከእያንዳንዱ ስንት"},
        # A shop's own posts (D-210).
        "btn_posts": {"en": "📥 My drafts", "am": "📥 ረቂቆቼ"},
        "posts_which_shop": {
            "en": "📥 Your posts are arriving. You work in several shops: for which one are they?",
            "am": "📥 ፖስቶችዎ እየደረሱ ነው። በተለያዩ ሱቆች ውስጥ ይሠራሉ፦ ፖስቶቹ ለየትኛው ሱቅ ናቸው?",
        },
        "posts_for": {
            "en": "📥 These posts are for {shop}. One answer comes when all have arrived.",
            "am": "📥 እነዚህ ፖስቶች ለ{shop} ናቸው። ሁሉም ሲደርሱ አንድ መልስ ይመጣል።",
        },
        "posts_no_shop": {
            "en": "Posts and photos that you send here become products of a shop on [[brand]]. You have no "
            "shop yet. Open one with the button; it is free. Then send your posts here again.",
            "am": "ወደዚህ የሚልኳቸው ፖስቶችና ፎቶዎች በ[[brand:am]] ላይ የሱቅ ምርቶች ይሆናሉ። እርስዎ ገና ሱቅ የለዎትም። በቁልፉ ይክፈቱ፤ "
            "ነፃ ነው። ከዚያ ፖስቶችዎን እንደገና ወደዚህ ይላኩ።",
        },
        "posts_not_allowed": {
            "en": "Your role in this shop does not put up products, so nothing was made of the posts. Ask "
            "the shop's owner.",
            "am": "በዚህ ሱቅ ያለዎት ሚና ምርት ማስገባትን አይጨምርም፤ ስለዚህ ከፖስቶቹ ምንም አልተሠራም። የሱቁን ባለቤት ይጠይቁ።",
        },
        "posts_too_many": {
            "en": "These are too many posts for one hour. What came until now is kept. Send the rest in an "
            "hour.",
            "am": "እነዚህ ለአንድ ሰዓት በጣም ብዙ ፖስቶች ናቸው። እስካሁን የደረሱት ተቀምጠዋል። የቀሩትን ከአንድ ሰዓት በኋላ ይላኩ።",
        },
        "btn_open_shop": {"en": "Open a shop", "am": "ሱቅ ይክፈቱ"},
        "sizes_title": {
            "en": "{name} ({ref}). In the shop now:",
            "am": "{name} ({ref})። አሁን በሱቁ ያለው፦",
        },
        "sizes_line": {"en": "{which}: {on_hand}", "am": "{which}፦ {on_hand}"},
        "sizes_line_kept": {
            "en": "{which}: {on_hand}, {kept} of them kept for orders",
            "am": "{which}፦ {on_hand}፣ ከእነሱ ለትዕዛዝ የተቀመጡ {kept}",
        },
        "sizes_how": {
            "en": "One press on ➖ or ➕ is one piece. Or write several at once: /stock {ref} 41=3, 42=0",
            "am": "➖ ወይም ➕ን አንዴ ሲጫኑ አንድ ዕቃ ነው። ወይም ብዙዎቹን በአንዴ ይጻፉ፦ /stock {ref} 41=3, 42=0",
        },
        "sizes_back": {
            "en": "Pieces of orders that were called off are in the shop again, and no size counts "
            "them: {which}. Press ➕ at the right size.",
            "am": "ከተሰረዙ ትዕዛዞች የተመለሱ ዕቃዎች በሱቁ አሉ፤ በየትኛውም መጠን አልተቆጠሩም፦ {which}። "
            "በትክክለኛው መጠን ላይ ➕ን ይጫኑ።",
        },
        "sizes_set": {"en": "✅ Saved.", "am": "✅ ተቀምጧል።"},
        "sizes_unclear": {
            "en": "I could not read that, so nothing was changed. This product comes in these:",
            "am": "የጻፉትን ማንበብ አልቻልኩም፤ ስለዚህ ምንም አልተቀየረም። ይህ ዕቃ የሚመጣው በእነዚህ ነው፦",
        },
        "sizes_kept": {
            "en": "This many are kept for orders, so it cannot be less. Look at /orders.",
            "am": "ይህን ያህል ለትዕዛዝ የተቀመጠ ስለሆነ ከዚህ ማነስ አይችልም። /orders ይመልከቱ።",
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
            "buyers pay: [[brand]], Seller centre, “Where buyers pay you”.",
            "am": "ትዕዛዝ {code} የዲጂታል ዕቃ ነው። የሱቁ ባለቤት መጀመሪያ ገዢዎች የት እንደሚከፍሉ መጻፍ አለባቸው፦ [[brand:am]]፣ "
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
            "en": "The buyer collects order {code} at the shop: enter their handover code in [[brand]].",
            "am": "ገዢው ትዕዛዝ {code}ን ከሱቁ ይወስዳሉ፤ የማስረከቢያ ኮዳቸውን በ[[brand:am]] ያስገቡ።",
        },
        "err_way_details_missing": {
            "en": "Order {code} goes to another town. Open it in [[brand]] and write with whom it goes, a "
            "number to call and the day on which it should arrive. The buyer is waiting for this.",
            "am": "ትዕዛዝ {code} ወደ ሌላ ከተማ ይሄዳል። በ[[brand:am]] ይክፈቱትና በማን እንደሚሄድ፣ የሚደወልበትን ቁጥርና መድረስ ያለበትን ቀን "
            "ይጻፉ። ገዢው ይህን ይጠብቃል።",
        },
        "err_away_day_out_of_range": {
            "en": "That day is too near or too far. Choose another one.",
            "am": "ያ ቀን በጣም ቅርብ ወይም በጣም ሩቅ ነው። ሌላ ይምረጡ።",
        },
        "err_rest_day_not_found": {
            "en": "That day is over, or it is no day of rest any more. Nothing is to be done.",
            "am": "ያ ቀን አልፏል፣ ወይም ከእንግዲህ የእረፍት ቀን አይደለም። ማድረግ ያለብዎት ነገር የለም።",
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
            "en": "That listing was removed. Create it again in [[brand]] to relist.",
            "am": "ያ ዕቃ ተወግዷል። እንደገና ለሽያጭ ለማቅረብ በ[[brand:am]] እንደ አዲስ ይፍጠሩት።",
        },
        "err_offer_not_found": {"en": "That listing was not found.", "am": "ያ ዕቃ አልተገኘም።"},
    }
)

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


def refusal(code: str, language: str | None) -> str:
    """Why nothing was done about a shop itself, not about an order of it: another shop, or one that
    somebody has left, looks like one that is not there, and the words for that speak of an order."""
    return error_text("permission_denied" if code == "seller_not_found" else code, language)
