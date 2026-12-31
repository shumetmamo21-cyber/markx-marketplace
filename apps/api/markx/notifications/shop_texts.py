"""What MarkX tells a shop about its days (D-184), in Telegram and by email.

* `WAITED`: the shop has opened. One message for all orders that came while it was closed: how many,
  and until when they wait.
* `REST_DAY`: a day of rest for everybody comes, on which the shop counts as closed, with one press
  for a shop that is open all the same.
* `WEEK`: the figures of the week by email, for whoever has no Telegram. In Telegram they are as they
  were (`texts.TELEGRAM_TEXTS`).
* `STOPPED` and `GOES_ON` (D-187): new orders stop because of an unpaid bill, and go on again, for
  whoever handles the orders and does not see the bills. No sum.

Only numbers, days and moments are filled in, the shop's public name on its first line, and the name
that the super administrator gave to a day of rest.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from markx.core.brand import named
from markx.core.ethiopian import day_in_words, moment_in_words

WAITED = "seller.orders_waited"
REST_DAY = "seller.rest_day"
WEEK = "seller.weekly_report"
STOPPED = "seller.orders_paused"
GOES_ON = "seller.orders_resumed"
# In Telegram the words are these too.
IN_TELEGRAM = frozenset({WAITED, REST_DAY, STOPPED, GOES_ON})
TEMPLATES = frozenset({WAITED, REST_DAY, WEEK, STOPPED, GOES_ON})

SUBJECTS: dict[str, dict[str, str]] = named(
    {
        WAITED: {
            "en": "Orders came while your shop was closed: please answer",
            "am": "ሱቅዎ ዝግ ሳለ ትዕዛዞች መጥተዋል፦ እባክዎ መልስ ይስጡ",
        },
        REST_DAY: {
            "en": "A day of rest: is your shop open?",
            "am": "የእረፍት ቀን፦ ሱቅዎ ክፍት ነው?",
        },
        WEEK: {"en": "Your shop's week on [[brand]]", "am": "የሱቅዎ ሳምንት በ[[brand:am]]"},
        STOPPED: {
            "en": "The shop's new orders are paused: a bill is unpaid",
            "am": "የሱቁ አዳዲስ ትዕዛዞች ቆመዋል፦ ያልተከፈለ የሂሳብ መጠየቂያ አለ",
        },
        GOES_ON: {
            "en": "The shop takes new orders again",
            "am": "ሱቁ እንደገና አዳዲስ ትዕዛዞችን ይቀበላል",
        },
    }
)
BUTTON: dict[str, dict[str, str]] = {
    WAITED: {"en": "Open the orders", "am": "ትዕዛዞቹን ክፈት"},
    REST_DAY: {"en": "Open the page of your hours", "am": "የሥራ ሰዓትዎን ገጽ ክፈት"},
    WEEK: {"en": "Open your shop", "am": "ሱቅዎን ክፈት"},
    STOPPED: {"en": "Open the orders", "am": "ትዕዛዞቹን ክፈት"},
    GOES_ON: {"en": "Open the orders", "am": "ትዕዛዞቹን ክፈት"},
}
# Where each leads, below the shop's own part of the Seller centre.
PATH: dict[str, str] = {
    WAITED: "/orders", REST_DAY: "/hours", WEEK: "", STOPPED: "/orders", GOES_ON: "/orders",
}  # fmt: skip

_WAITED = {
    "en": (
        "One order came while your shop was closed, or just before. Please answer it by {until}.",
        "{count} orders came while your shop was closed, or just before. Please answer them by "
        "{until}.",
    ),
    "am": (
        "ሱቅዎ ዝግ ሳለ ወይም ሊዘጋ ሲል አንድ ትዕዛዝ መጥቷል። እባክዎ እስከ {until} ድረስ መልስ ይስጡ።",
        "ሱቅዎ ዝግ ሳለ ወይም ሊዘጋ ሲል {count} ትዕዛዞች መጥተዋል። እባክዎ እስከ {until} ድረስ መልስ ይስጡ።",
    ),
}
_REST_DAY = {
    "en": "{day} is a day of rest for everybody: {name}. On that day your shop counts as closed: "
    "orders that come wait until you open again. Are you open on that day?",
    "am": "{day} ለሁሉም የእረፍት ቀን ነው፦ {name}። በዚያ ቀን ሱቅዎ እንደ ዝግ ይቆጠራል፦ የሚመጡ ትዕዛዞች ሱቅዎ እንደገና "
    "እስኪከፈት ይጠብቃሉ። በዚያ ቀን ክፍት ነዎት?",
}
_PRESS = {
    "telegram": {
        "en": "Then press “We are open” below.",
        "am": "ከሆነ ከታች «ክፍት ነን»ን ይጫኑ።",
    },
    "email": {
        "en": "Then open the page and press “We are open on this day”.",
        "am": "ከሆነ ገጹን ከፍተው «በዚህ ቀን ክፍት ነን»ን ይጫኑ።",
    },
}
_WEEK = {
    "en": "The week from {week}: {received} orders received, {confirmed} accepted, {completed} "
    "completed.",
    "am": "ከ{week} ጀምሮ ያለው ሳምንት፦ {received} ትዕዛዞች ደርሰዋል፣ {confirmed} ተቀብለዋል፣ {completed} ተጠናቀዋል።",
}
_TO_CHECK = {
    "en": "{to_confirm} of your prices need checking. When they are all still right, one press on "
    "the first page of your shop confirms them.",
    "am": "{to_confirm} ዋጋዎችዎ መረጋገጥ አለባቸው። ሁሉም አሁንም ትክክል ከሆኑ በሱቅዎ የመጀመሪያ ገጽ ላይ በአንድ መንካት ያረጋግጧቸው።",
}
_OF_A_BILL: dict[str, dict[str, str]] = named(
    {
        STOPPED: {
            "en": "New orders are paused, because [[a brand]] fee bill of the shop is unpaid. Orders already "
            "placed continue: please go on with them. The shop's owner has the bill.",
            "am": "የሱቁ አንድ የ[[brand:am]] ክፍያ የሂሳብ መጠየቂያ ስላልተከፈለ አዳዲስ ትዕዛዞች ቆመዋል። ቀድመው የገቡ ትዕዛዞች ይቀጥላሉ፦ እባክዎ "
            "ሥራቸውን ይቀጥሉ። የሂሳብ መጠየቂያው ያለው የሱቁ ባለቤት ዘንድ ነው።",
        },
        GOES_ON: {
            "en": "The shop takes new orders again.",
            "am": "ሱቁ እንደገና አዳዲስ ትዕዛዞችን ይቀበላል።",
        },
    }
)
_SHOP = {"en": "Shop: {shop}", "am": "ሱቅ፦ {shop}"}
_NOT_ONE_PLAIN_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
MOST = 200


class Missing(ValueError):
    """The message lacks what its words need, or has what may not leave the server."""


def _count(params: Mapping[str, Any], key: str) -> int:
    value = params.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 1_000_000:
        raise Missing(key)
    return value


def _line(params: Mapping[str, Any], key: str) -> str:
    value = params.get(key)
    if not isinstance(value, str) or not value.strip() or _NOT_ONE_PLAIN_LINE.search(value):
        raise Missing(key)
    return value.strip()[:MOST]


def _day(params: Mapping[str, Any], key: str) -> date:
    try:
        return date.fromisoformat(str(params[key]))
    except (KeyError, ValueError):
        raise Missing(key) from None


def lines(
    template: str, params: Mapping[str, Any], language: str, *, by_email: bool
) -> tuple[str, ...]:
    """The message, a paragraph for each line; the shop's name first, for somebody who has two."""
    lang = "en" if language == "en" else "am"
    if template == WAITED:
        count = _count(params, "count")
        try:
            until = datetime.fromisoformat(str(params["until"]))
        except (KeyError, ValueError):
            raise Missing("until") from None
        one, many = _WAITED[lang]
        words = one if count == 1 else many.replace("{count}", str(count))
        said: tuple[str, ...] = (words.replace("{until}", moment_in_words(until, lang)),)
    elif template == REST_DAY:
        words = _REST_DAY[lang].replace("{day}", day_in_words(_day(params, "day"), lang))
        press = _PRESS["email" if by_email else "telegram"][lang]
        # Filled last and alone, so nothing in a name is read as a placeholder.
        said = (words.replace("{name}", _line(params, f"name_{lang}")) + " " + press,)
    elif template in _OF_A_BILL:
        said = (_OF_A_BILL[template][lang],)
    else:
        words = _WEEK[lang].replace("{week}", day_in_words(_day(params, "week_start"), lang))
        for name, key in (
            ("received", "orders_received"), ("confirmed", "orders_confirmed"),
            ("completed", "completed"),
        ):  # fmt: skip
            words = words.replace("{" + name + "}", str(_count(params, key)))
        said = (words,)
        if to_confirm := _count(params, "prices_to_confirm"):
            said += (_TO_CHECK[lang].replace("{to_confirm}", str(to_confirm)),)
    if params.get("shop_name") is None:
        return said
    return (_SHOP[lang].replace("{shop}", _line(params, "shop_name")), *said)
