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
TEMPLATES = frozenset({NEWS, WAITING, ORDER, ORDERS_AT_NIGHT})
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

_HEAD: dict[str, dict[str, str]] = named(
    {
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
