"""The words of what MarkX tells its own staff (D-146), in English and Amharic.

What came in just now (`staff.news`), each morning what waits (`staff.waiting`), and what
happens with the orders (`staff.order`, `staff.orders_at_night`). They say at most a shop's
public name, an order's code and numbers: never a person, a phone number, an address, or what
somebody wrote. `render` refuses anything else, as `texts.render_telegram` does.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from typing import Any

from markx.core.brand import named
from markx.core.codes import is_order_code
from markx.core.ethiopian import date_in_words

NEWS, WAITING = "staff.news", "staff.waiting"
# What happened with one order, and with orders at night (D-165).
ORDER, ORDERS_AT_NIGHT = "staff.order", "staff.orders_at_night"
# Somebody was refused because of strangers, the first time on a day (D-208).
PEOPLE_REFUSED = "staff.people_refused"
TEMPLATES = frozenset({NEWS, WAITING, ORDER, ORDERS_AT_NIGHT, PEOPLE_REFUSED})
# So many lines of news; the rest is a number.
LINES_AT_MOST = 10
ORDERS_AT_MOST = 20
# Telegram takes 4,096 letters in one message.
ORDERS_LETTERS = 3_400
SHOPS_AT_MOST = 3
MAX_NAME = 120
MAX_COUNT = 1_000_000

# The names of the lists: those of the menu of the staff area (a test compares), or, where
# only a part of a page waits, what that part is.
LISTS: dict[str, dict[str, str]] = {
    "problems": {"en": "Problems", "am": "ችግሮች"},
    "orders": {"en": "Orders that need somebody", "am": "ሰው የሚፈልጉ ትዕዛዞች"},
    "alerts": {"en": "Operations", "am": "ኦፕሬሽንስ"},
    "applications": {"en": "Seller applications", "am": "የሻጭ ማመልከቻዎች"},
    "dispatch": {"en": "Dispatch board", "am": "የመላኪያ ሰሌዳ"},
    "removals": {"en": "Account recovery", "am": "መለያ ማስመለሻ"},
    "data_requests": {"en": "Requests about data", "am": "ስለ መረጃ የቀረቡ ጥያቄዎች"},
    "reports": {"en": "Reports", "am": "ሪፖርቶች"},
    "channels": {"en": "Channels of two shops", "am": "የሁለት ሱቆች ቻናሎች"},
    "shops_to_call": {"en": "Shops to call", "am": "የሚደወልላቸው ሱቆች"},
    "to_call": {"en": "Asked for: to call", "am": "የተጠየቁ ምርቶች፦ የሚደወልላቸው"},
    "bill_claims": {"en": "Shops that say they paid", "am": "ከፍለናል ያሉ ሱቆች"},
    "yearly_checks": {"en": "Shops to check again", "am": "እንደገና የሚረጋገጡ ሱቆች"},
    "bills": {"en": "Bills to send", "am": "የሚላኩ የሂሳብ መጠየቂያዎች"},
    "new_staff": {"en": "Staff accounts to confirm", "am": "የሚረጋገጡ የሰራተኛ መለያዎች"},
    "proposals": {"en": "Products to approve", "am": "የሚጸድቁ ምርቶች"},
    "reviews": {"en": "Reviews", "am": "ግምገማዎች"},
    "asked_for": {"en": "Asked for", "am": "የተጠየቁ ምርቶች"},
}

# What a rule is called, in the message and on "Today" (`ops/refused.py`): first those that count
# strangers together, then what one person may do.
REFUSED_RULES: dict[str, dict[str, str]] = {
    "orders_of_an_address": {
        "en": "Too many orders with an unconfirmed number from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ ያልተረጋገጠ ቁጥር ያላቸው በጣም ብዙ ትዕዛዞች",
    },
    "accounts_of_an_address": {
        "en": "Too many new accounts from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በጣም ብዙ አዲስ መለያዎች",
    },
    "passwords_of_an_address": {
        "en": "Too many wrong passwords from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በጣም ብዙ የተሳሳቱ የይለፍ ቃላት",
    },
    "sign_ins_of_an_address": {
        "en": "Too many sign-ins begun from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በጣም ብዙ የተጀመሩ መግቢያዎች",
    },
    "emails_of_an_address": {
        "en": "Too many emails asked for from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በጣም ብዙ የኢሜይል ጥያቄዎች",
    },
    "phones_of_an_address": {
        "en": "Too many phones asked for news from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ ዜና የጠየቁ በጣም ብዙ ስልኮች",
    },
    "wishes_of_an_address": {
        "en": "Too many products asked for from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በጣም ብዙ የተጠየቁ ምርቶች",
    },
    "reports_of_an_address": {
        "en": "Too many reports from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በጣም ብዙ ሪፖርቶች",
    },
    "looking": {
        "en": "Too many searches from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በጣም ብዙ ፍለጋዎች",
    },
    "questions_of_a_shop": {
        "en": "A shop got too many questions in one day",
        "am": "አንድ ሱቅ በአንድ ቀን በጣም ብዙ ጥያቄዎች ደርሰውታል",
    },
    "sign_in_busy": {
        "en": "Too many people signed in at the same moment",
        "am": "በአንድ ቅጽበት በጣም ብዙ ሰዎች ገብተዋል",
    },
    "front_door": {
        "en": "Too many pages opened at once from one internet address",
        "am": "ከአንድ የኢንተርኔት አድራሻ በአንድ ጊዜ በጣም ብዙ የተከፈቱ ገጾች",
    },
    "open_orders": {
        "en": "As many open orders as one person may have",
        "am": "አንድ ሰው ሊኖሩት የሚችሉት ገና ያልተጠናቀቁ ትዕዛዞች ቁጥር ሞልቷል",
    },
    "order_too_large": {
        "en": "An order above the highest sum",
        "am": "ከተፈቀደው ከፍተኛ ዋጋ በላይ የሆነ ትዕዛዝ",
    },
    "waiting_pieces": {
        "en": "As many pieces as one person may order before the shop answers",
        "am": "አንድ ሰው ሱቁ መልስ ከመስጠቱ በፊት ማዘዝ የሚችለው ብዛት ሞልቷል",
    },
    "cancellations": {
        "en": "Several orders cancelled by the same person",
        "am": "አንድ ሰው በርካታ ትዕዛዞችን ሰርዟል",
    },
    "own_questions": {
        "en": "As many questions as one person may ask in a day",
        "am": "አንድ ሰው በቀን ሊጠይቅ የሚችለው የጥያቄ ቁጥር ሞልቷል",
    },
}
_REFUSED_PEOPLE = {
    "en": "People turned away in the last 24 hours because of others: {n}",
    "am": "ባለፉት 24 ሰዓታት በሌሎች ሰዎች ምክንያት የተከለከሉ ሰዎች፦ {n}",
}
_REFUSED_NEXT = {
    "en": "“Today” in the staff area shows it as it is now. In “Settings” the limit can be made higher.",
    "am": "በሰራተኞች ክፍል «ዛሬ» የሚለው ገጽ አሁን ያለውን ያሳያል። ገደቡን በ«ቅንብሮች» ውስጥ ከፍ ማድረግ ይቻላል።",
}

_HEAD: dict[str, dict[str, str]] = named(
    {
        PEOPLE_REFUSED: {
            "en": "[[brand]]: buyers were turned away today",
            "am": "[[brand:am]]፦ ዛሬ የተከለከሉ ገዢዎች አሉ",
        },
        NEWS: {"en": "[[brand]], for the staff:", "am": "[[brand:am]]፣ ለሰራተኞች፦"},
        WAITING: {"en": "[[brand]]: what waits for you", "am": "[[brand:am]]፦ እርስዎን የሚጠብቁ ሥራዎች"},
        ORDER: {"en": "[[brand]], for the staff:", "am": "[[brand:am]]፣ ለሰራተኞች፦"},
        ORDERS_AT_NIGHT: {
            "en": "[[brand]]: what happened with orders since the evening",
            "am": "[[brand:am]]፦ ከምሽት ጀምሮ በትዕዛዞች ላይ የሆነው",
        },
    }
)
_NEWS: dict[str, dict[str, str]] = named(
    {
        "shop_applied": {"en": "A shop applied: {name}", "am": "ሱቅ አመልክቷል፦ {name}"},
        "shop_came_back": {
            "en": "A shop came back with what was missing: {name}",
            "am": "ሱቅ የጎደለውን አሟልቶ ተመልሷል፦ {name}",
        },
        "problem_reported": {
            "en": "A problem with order {code} needs a decision",
            "am": "የትዕዛዝ {code} ችግር ውሳኔ ይፈልጋል",
        },
        "digital_help": {
            "en": "The buyer of a digital product asks [[brand]] for help: order {code}",
            "am": "የዲጂታል ዕቃ ገዢ የ[[brand:am]]ን እርዳታ ጠይቀዋል፦ ትዕዛዝ {code}",
        },
    }
)
_ORDERS: dict[str, dict[str, str]] = {
    "order_came": {"en": "A new order: {code}, from {shop}", "am": "አዲስ ትዕዛዝ፦ {code}፣ ከ«{shop}»"},
    "order_unanswered": {
        "en": "{shop} has not answered order {code}. Minutes left: {minutes}",
        "am": "{shop} ለትዕዛዝ {code} ገና መልስ አልሰጠም። የቀሩት ደቂቃዎች፦ {minutes}",
    },
    "order_declined": {
        "en": "{shop} said no to order {code}",
        "am": "{shop} ትዕዛዝ {code}ን አልተቀበለም",
    },
    "order_expired": {
        # Another shop may still bring its part of the order.
        "en": "{shop} let the time for order {code} pass. What was ordered from it has ended",
        "am": "{shop} ለትዕዛዝ {code} በጊዜው መልስ አልሰጠም። ከእሱ የታዘዘው አብቅቷል",
    },
    "order_failed": {
        "en": "The delivery of order {code} from {shop} did not work",
        "am": "የትዕዛዝ {code} ማድረስ አልተሳካም፤ ሱቁ {shop} ነው",
    },
    "order_problem": {
        "en": "The buyer of order {code} says that something is wrong. {shop} and the buyer settle it "
        "themselves first",
        "am": "የትዕዛዝ {code} ገዢ አንድ ችግር እንዳለ ተናግረዋል። መጀመሪያ {shop} እና ገዢው ራሳቸው ይፈቱታል",
    },
    "order_done": {
        "en": "Order {code} from {shop} was handed over and paid: {number} of {of}",
        "am": "ከ«{shop}» የታዘዘውን {code} ገዢው ተረክበዋል፣ ተከፍሏልም፦ ከ{of} {number}ኛው",
    },
}
_AND_MORE = {"en": "{names} and {n} more", "am": "{names} እና ሌሎች {n}"}
# D-098: nobody decides about a shop, or an order, of their own.
_OWN = {
    "en": "This is your own: another member of staff must decide.",
    "am": "ይህ የራስዎ ነው፦ ሌላ ሰራተኛ መወሰን አለበት።",
}
_OWN_SOME = {
    "en": "{n} of them your own: another member of staff must decide.",
    "am": "ከእነዚህ {n} የራስዎ፦ ሌላ ሰራተኛ መወሰን አለበት።",
}
_MORE = {"en": "And {n} more.", "am": "ሌሎች {n}ም አሉ።"}
_SINCE = {"en": "{list}: {n}, the oldest since {day}", "am": "{list}፦ {n}፣ የቆየው ከ{day} ጀምሮ"}
_NO_DAY = {"en": "{list}: {n}", "am": "{list}፦ {n}"}
_NEW = {
    "en": "New since the last message: {n}",
    "am": "ከመጨረሻው መልዕክት በኋላ የመጡ፦ {n}",
}
_NOT_PLAIN = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class Unsafe(ValueError):
    """Something that such a message may not carry."""


def _lang(language: str) -> str:
    return "en" if language == "en" else "am"


def _number(value: Any) -> str:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= MAX_COUNT:
        raise Unsafe("a message to staff needs a whole number")
    return str(value)


def plain(name: str | None) -> str | None:
    """A shop's name as one line: a sign that no message may carry becomes a space, so
    that one shop's name never holds back what else there is to say."""
    return " ".join(_NOT_PLAIN.sub(" ", name).split()) or "?" if name is not None else None


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or _NOT_PLAIN.search(value):
        raise Unsafe("a shop's name is one plain line")
    return value if len(value) <= MAX_NAME else value[: MAX_NAME - 1] + "…"


def _code(value: Any) -> str:
    if not isinstance(value, str) or not is_order_code(value):
        raise Unsafe("a message to staff needs a plain order code")
    return value


def _day(value: Any, lang: str) -> str:
    try:
        day = date.fromisoformat(str(value))
    except ValueError:
        raise Unsafe("a message to staff needs a real date") from None
    return date_in_words(day, lang)


def news_line(one: Mapping[str, Any], language: str) -> str:
    lang = _lang(language)
    words = _NEWS.get(str(one.get("kind")))
    if words is None:
        raise Unsafe("a message to staff has no words for that")
    line = words[lang]
    # Filled alone and last, so nothing in a name is read as a placeholder.
    line = (
        line.replace("{name}", _name(one.get("name")))
        if "{name}" in line
        else line.replace("{code}", _code(one.get("code")))
    )
    return f"{line}. {_OWN[lang]}" if one.get("own") else line


def order_line(one: Mapping[str, Any], language: str) -> str:
    """One thing that happened with an order (D-165): its code, the shop's public name and numbers."""
    lang = _lang(language)
    words = _ORDERS.get(str(one.get("kind")))
    if words is None:
        raise Unsafe("a message to staff has no words for that")
    names = [_name(name) for name in one.get("names") or []]
    if not names:
        raise Unsafe("a message about an order names its shop")
    line = words[lang]
    # Something is joined to the name: ከ«…» (D-200), and then each of several has its own marks.
    marked = "«{shop}»" in line
    line = line.replace("«{shop}»", "{shop}")
    shop = ("፣ " if lang == "am" else ", ").join(
        f"«{name}»" if marked else name for name in names[:SHOPS_AT_MOST]
    )
    if len(names) > SHOPS_AT_MOST:
        shop = (
            _AND_MORE[lang].replace("{n}", str(len(names) - SHOPS_AT_MOST)).replace("{names}", shop)
        )
    line = line.replace("{code}", _code(one.get("code")))
    for number in ("minutes", "number", "of"):
        if f"{{{number}}}" in line:
            line = line.replace(f"{{{number}}}", _number(one.get(number)))
    # Last, so nothing in a name is read as a placeholder.
    return line.replace("{shop}", shop)


def list_line(one: Mapping[str, Any], language: str) -> str:
    lang = _lang(language)
    names = LISTS.get(str(one.get("key")))
    if names is None:
        raise Unsafe("a message to staff has no words for that list")
    since = one.get("since")
    words = _SINCE[lang] if since else _NO_DAY[lang]
    line = words.replace("{list}", names[lang]).replace("{n}", _number(one.get("count")))
    if since:
        line = line.replace("{day}", _day(since, lang))
    if one.get("own"):
        line += ". " + _OWN_SOME[lang].replace("{n}", _number(one["own"]))
    return line


def lines(template: str, params: Mapping[str, Any], language: str) -> list[str]:
    """What the message says, a line for each thing, without its first line."""
    lang = _lang(language)
    if template == NEWS:
        news = list(params.get("news") or [])
        out = [news_line(one, lang) for one in news[:LINES_AT_MOST]]
        if len(news) > LINES_AT_MOST:
            out.append(_MORE[lang].replace("{n}", str(len(news) - LINES_AT_MOST)))
    elif template in (ORDER, ORDERS_AT_NIGHT):
        orders = list(params.get("orders") or [])
        out = []
        for one in orders[:ORDERS_AT_MOST]:
            line = order_line(one, lang)
            if out and sum(map(len, out)) + len(line) > ORDERS_LETTERS:
                break
            out.append(line)
        if len(orders) > len(out):
            out.append(_MORE[lang].replace("{n}", str(len(orders) - len(out))))
    elif template == PEOPLE_REFUSED:
        out = [_REFUSED_PEOPLE[lang].replace("{n}", _number(params.get("people")))]
        for one in params.get("rules") or []:
            words = REFUSED_RULES.get(str(one.get("rule")))
            if words is None:
                raise Unsafe("a message to staff has no words for that rule")
            out.append(
                f"{words[lang]}: {_number(one.get('count'))}"
                if lang == "en"
                else f"{words[lang]}፦ {_number(one.get('count'))}"
            )
        out.append(_REFUSED_NEXT[lang])
    else:
        out = [list_line(one, lang) for one in params.get("lists") or []]
        if params.get("new"):
            out.append(_NEW[lang].replace("{n}", _number(params["new"])))
    if not out:
        raise Unsafe("a message to staff that says nothing")
    return out


def render(template: str, params: Mapping[str, Any], language: str) -> str:
    head = _HEAD[template][_lang(language)]
    return "\n".join([head, *(f"• {line}" for line in lines(template, params, language))])
