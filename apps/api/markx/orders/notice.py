"""The notice a buyer reads before placing an order (blueprint D.10, C-27; D-110).

**PROVISIONAL (P-110-1), to be replaced by the founder's own wording before
going live.** The founder has not written this notice yet. The words below
are a plain draft by an engineering session: who sells, paying at the door,
checking the goods before paying, and how to raise a problem. The Amharic
needs the native editor's check.

**This file is the one place the notice lives.** To change the wording,
edit `TEXT` below and nothing else: the review step of the signed-in
checkout and of the guest checkout both show exactly these words, in the
buyer's language, right above the "Place order" button. Keep the two
placeholders where they make sense:

- `{sellers}`: the legal names of the shops in this order, filled in by the
  server from the review step's own figures;
- `{hours}`: how long after delivery a buyer may report a problem
  (the setting `orders.problem_window_hours`), so the notice never promises
  a different time than the order page allows.

When the wording changes, change `VERSION` too, so it is clear which words a
buyer was shown.

A digital order (D-115) has its own notice, `DIGITAL_TEXT`, with its own
`DIGITAL_VERSION`: nothing is carried, so there is no door to pay at. It says
exactly how such an order is paid and handed over: the shop confirms, the
buyer pays the shop directly, and the shop's recorded payment releases the
item. It is also a PROVISIONAL draft (P-115-7); `{minutes}` is how long one
download link works.

The notice is not a business rule and changes no limit, price or check: it
tells the buyer the rules that already apply.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from markx.core import settings_store
from markx.core.brand import named
from markx.orders.digital import DOWNLOAD_LINK_SECONDS

VERSION = "c27-draft-2026-12-31"
PROVISIONAL = True

TEXT: dict[str, dict[str, str]] = named(
    {
        "en": {
            "title": "Before you place your order",
            "who_sells": (
                "You are buying from {sellers}. Each shop sells its own goods and is responsible "
                "for them. [[brand]] connects you with the shop: it does not sell the goods and never "
                "holds your money."
            ),
            "pay_at_door": (
                "You pay the shop when you receive your order, in the way you chose. Do not pay "
                "anyone before the goods are in front of you."
            ),
            "check_goods": (
                "Check the goods before you pay: that they are what you ordered, that they work and "
                "that nothing is damaged. Give your handover code only after you have checked them. "
                "If something is wrong, do not pay and do not give the code."
            ),
            "problem_account": (
                "If there is a problem after you receive the goods, report it from your order page "
                "within {hours} hours. You and the shop settle it there; if you cannot, [[brand]] staff "
                "decide. The shop pays money back to you directly."
            ),
            "problem_guest": (
                "If there is a problem after you receive the goods, report it within {hours} hours on "
                "the page behind your order's link: keep that link. You and the shop settle it there; "
                "if you cannot, [[brand]] staff decide. Until the shop answers, you can cancel there; once "
                "it confirms, its phone number is shown."
            ),
        },
        "am": {
            "title": "ትዕዛዝዎን ከማስገባትዎ በፊት",
            "who_sells": (
                "የሚገዙት ከ{sellers} ነው። እያንዳንዱ ሱቅ የራሱን ዕቃ ይሸጣል፤ ለዕቃውም ኃላፊነት አለበት። "
                "[[brand:am]] ከሱቁ ጋር ያገናኝዎታል፦ ዕቃውን አይሸጥም፤ ገንዘብዎንም ፈጽሞ አይይዝም።"
            ),
            "pay_at_door": (
                "ክፍያውን ለሱቁ የሚፈጽሙት ትዕዛዝዎን ሲቀበሉ ነው፣ በመረጡት የክፍያ መንገድ። ዕቃው በፊትዎ ሳይቀርብ ለማንም አይክፈሉ።"
            ),
            "check_goods": (
                "ከመክፈልዎ በፊት ዕቃውን ይፈትሹ፦ ያዘዙት መሆኑን፣ እንደሚሠራና ምንም ጉዳት እንደሌለበት። "
                "የማስረከቢያ ኮድዎን የሚሰጡት ከፈተሹ በኋላ ብቻ ነው። ችግር ካለ አይክፈሉ፤ ኮዱንም አይስጡ።"
            ),
            "problem_account": (
                "ዕቃውን ከተቀበሉ በኋላ ችግር ካጋጠመዎ፣ በ{hours} ሰዓት ውስጥ ከትዕዛዝ ገጽዎ ያሳውቁ። እዚያው ከሱቁ ጋር ትፈቱታላችሁ፤ "
                "ካልተስማማችሁ የ[[brand:am]] ሰራተኞች ይወስናሉ። ገንዘብ ከተመለሰ በቀጥታ የሚከፍልዎት ሱቁ ነው።"
            ),
            "problem_guest": (
                "ዕቃውን ከተቀበሉ በኋላ ችግር ካጋጠመዎ፣ በ{hours} ሰዓት ውስጥ በትዕዛዝዎ ሊንክ በሚከፈተው ገጽ ላይ ያሳውቁ፦ ሊንኩን "
                "ያስቀምጡ። እዚያው ከሱቁ ጋር ትፈቱታላችሁ፤ ካልተስማማችሁ የ[[brand:am]] ሰራተኞች ይወስናሉ። ሱቁ መልስ እስኪሰጥ ድረስ እዚያው "
                "መሰረዝ ይችላሉ፤ ሱቁ ካረጋገጠ በኋላ ስልክ ቁጥሩ ይታያል።"
            ),
        },
    }
)

DIGITAL_VERSION = "d115-draft-2026-12-28"

DIGITAL_TEXT: dict[str, dict[str, str]] = named(
    {
        "en": {
            "title": "Before you place your order",
            "how_it_works": (
                "This is a digital item: nothing is carried to you, so no delivery address is "
                "needed. The shop confirms your order first."
            ),
            "pay_shop": (
                "Once the shop confirms, pay the shop directly in the way you chose: telebirr, bank "
                "transfer or ETHQR. Your order page shows the amount. Cash is not used for digital "
                "items, and [[brand]] never holds your money."
            ),
            "release": (
                "As soon as the shop records your payment, [[brand]] gives you the item on your order "
                "page, and in a Telegram message if your account is linked to Telegram: a file to "
                "download, a licence key or the shop's own link. A download link works only for "
                "you, signed in, for {minutes} minutes; you can ask for a new one at any time."
            ),
            "problem": (
                "If the item is not what was described or does not work, report a problem from "
                "your order page within {hours} hours of receiving it. You and the shop settle it "
                "there; if you cannot, [[brand]] staff decide."
            ),
        },
        "am": {
            "title": "ትዕዛዝዎን ከማስገባትዎ በፊት",
            "how_it_works": (
                "ይህ ዲጂታል ዕቃ ነው፦ ወደ እርስዎ የሚላክ ነገር ስለሌለ የማድረሻ አድራሻ አያስፈልግም። መጀመሪያ ሱቁ ትዕዛዝዎን ያረጋግጣል።"
            ),
            "pay_shop": (
                "ሱቁ ካረጋገጠ በኋላ በመረጡት መንገድ ለሱቁ በቀጥታ ይክፈሉ፦ በቴሌብር፣ በባንክ ዝውውር ወይም በኢቲኪውአር። "
                "የሚከፍሉት መጠን በትዕዛዝ ገጽዎ ላይ ይታያል። ለዲጂታል ዕቃዎች በጥሬ ገንዘብ አይከፈልም፤ "
                "[[brand:am]]ም ገንዘብዎን ፈጽሞ አይይዝም።"
            ),
            "release": (
                "ሱቁ ክፍያዎን እንደመዘገበ [[brand:am]] ዕቃውን በትዕዛዝ ገጽዎ ላይ፣ መለያዎ ከቴሌግራም ጋር ከተገናኘም በቴሌግራም መልዕክት "
                "ይሰጥዎታል፦ የሚወርድ ፋይል፣ የፈቃድ ቁልፍ ወይም የሱቁ የራሱ ሊንክ። የማውረጃ ሊንክ የሚሠራው ለእርስዎ ብቻ፣ ገብተው ሳሉ፣ "
                "ለ{minutes} ደቂቃ ነው፤ አዲስ ሊንክ በማንኛውም ጊዜ መጠየቅ ይችላሉ።"
            ),
            "problem": (
                "ዕቃው እንደተገለጸው ካልሆነ ወይም ካልሠራ፣ ከተቀበሉት በኋላ በ{hours} ሰዓት ውስጥ ከትዕዛዝ ገጽዎ ችግሩን ያሳውቁ። እዚያው "
                "ከሱቁ ጋር ትፈቱታላችሁ፤ ካልተስማማችሁ የ[[brand:am]] ሰራተኞች ይወስናሉ።"
            ),
        },
    }
)

_PLACEHOLDER = re.compile(r"\{(sellers|hours|minutes)\}")

# The order the points are shown in; the last one depends on who is buying.
_POINTS = ("who_sells", "pay_at_door", "check_goods")


def _names(language: str, names: list[str]) -> str:
    """The names joined as "A", "A and B" or "A, B and C", in the buyer's language."""
    joiner, last = ("፣ ", " እና ") if language == "am" else (", ", " and ")
    if language == "am":
        # Something is joined to the first of them (D-200): ከ«…», so nobody reads it as a part of the name.
        names = [f"«{name}»" for name in names]
    if len(names) <= 1:
        return "".join(names)
    return joiner.join(names[:-1]) + last + names[-1]


def order_notice(
    db: Session,
    seller_legal_names: list[str],
    language: str,
    *,
    guest: bool,
    digital: bool = False,
) -> dict[str, Any]:
    """The notice for one review step: the title and its four points, in the
    buyer's language, with the shops' legal names and the problem window
    filled in. `guest` picks how a problem is raised: a guest does it on the page
    behind the order's link (D-176). `digital` gives a digital order's
    own notice (D-115): who sells, then how it is paid and handed over."""
    names = list(dict.fromkeys(name for name in seller_legal_names if name))
    hours = str(settings_store.get_int(db, "orders.problem_window_hours"))
    values = {
        "sellers": _names(language, names),
        "hours": hours,
        "minutes": str(DOWNLOAD_LINK_SECONDS // 60),
    }
    if digital:
        # Who sells is said in the same words as for any order.
        texts = [TEXT[language]["who_sells"]] + [
            DIGITAL_TEXT[language][key]
            for key in ("how_it_works", "pay_shop", "release", "problem")
        ]
        title, version = DIGITAL_TEXT[language]["title"], DIGITAL_VERSION
    else:
        words = TEXT[language]
        keys = (*_POINTS, "problem_guest" if guest else "problem_account")
        texts = [words[key] for key in keys]
        title, version = words["title"], VERSION
    # One pass, never `str.format`: a shop's legal name may hold braces, and
    # what is filled in is never read again as a placeholder.
    points = [_PLACEHOLDER.sub(lambda m: values[m.group(1)], text) for text in texts]
    return {
        "version": version,
        "provisional": PROVISIONAL,
        "title": title,
        "points": points,
    }
