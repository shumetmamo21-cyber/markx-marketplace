"""What a buyer without an account reads about an order they keep (D-167).

The news are those of a buyer with an account (`order_email_texts`), in the same words. An email
to a guest holds the order's link, its code and the news, and nothing about the place; and since
anybody can type somebody else's address, each says that it can be ended with one press, and how.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from markx.core.brand import named
from markx.core.codes import is_order_code
from markx.notifications import email_texts, order_email_texts
from markx.notifications.email import OutgoingEmail

# What can happen with an order that is brought to the door and has no account.
TEMPLATES = frozenset(
    {
        "order.seller_confirmed", "order.seller_declined", "order.seller_did_not_answer",
        "order.ready_for_collection", "order.out_for_delivery", "order.delivery_failed",
        "order.sent_by_transport", "order.sent_to_another_town",
        "order.delivery_failed_by_rider", "order.returned", "order.did_you_get_it",
        "order.cancelled_not_fulfilled", "order.talk", "order.decided_delivered",
        "order.decided_not_delivered", "order.confirmed_by_phone",
        # The last days of an order that a shop has accepted (D-184).
        "order.pick_up_waits", "order.pick_up_last_days", "order.not_sent_in_time",
        # A problem with the goods, and what comes of it (D-176).
        "order.problem_seller_replied", "order.problem_offer",
        "order.problem_offer_again", "order.problem_not_agreed", "order.problem_with_staff",
        "order.problem_decided", "order.problem_is_it_there", "order.problem_is_it_there_again",
        "order.problem_settled", "order.refunded", "dispute.decided",
    }
)  # fmt: skip

_KEEP = {
    "en": (
        "Your order {code}: keep this email",
        (
            "This is the link of your order {code}. With it you see how the order stands, and your "
            "handover code once the goods are packed. Until the shop answers you can also "
            "cancel.",
        ),
    ),
    "am": (
        "ትዕዛዝዎ {code}፦ ይህን ኢሜይል ያስቀምጡ",
        (
            (
                "ይህ የትዕዛዝዎ {code} ሊንክ ነው። በእሱ ትዕዛዙ የት እንደደረሰ፣ ዕቃው ከታሸገ በኋላም የማስረከቢያ ኮዱን ያያሉ። ሱቁ መልስ "
                "እስኪሰጥ ድረስ መሰረዝም ይችላሉ።"
            ),
        ),
    ),
}
_YOURS_ALONE = {
    "en": "Do not pass this email on: whoever has the link can see the order, cancel it, and settle a problem with it in your name.",
    "am": "ይህን ኢሜይል ለማንም አያስተላልፉ፦ ሊንኩ ያለው ሰው ሁሉ ትዕዛዙን ማየት፣ መሰረዝና በእርስዎ ስም ስለ ችግሩ መስማማት ይችላል።",
}
_WHY = named(
    {
        "en": "This address was given for an order without an account. [[brand]] writes here until the "
        "order has ended.",
        "am": "ይህ አድራሻ ያለ መለያ ለታዘዘ ትዕዛዝ ተሰጥቷል። [[brand:am]] ትዕዛዙ እስኪያበቃ ድረስ እዚህ ይጽፋል።",
    }
)
_LOST = {
    "en": (
        "Your open orders",
        "Somebody asked for the links of the open orders that are kept at this address. If it was "
        "not you, there is nothing to do.",
    ),
    "am": (
        "ገና ያልተጠናቀቁ ትዕዛዞችዎ",
        "በዚህ አድራሻ የተቀመጡ፣ ገና ያልተጠናቀቁ ትዕዛዞች ሊንኮች እንዲላኩ አንድ ሰው ጠይቋል። እርስዎ ካልሆኑ ምንም ማድረግ አያስፈልግም።",
    ),
}
_OPEN_ONE = {"en": "Open order {code}", "am": "ትዕዛዝ {code}ን ክፈት"}
_STOP = {
    "en": "No more emails about order {code}",
    "am": "ስለ ትዕዛዝ {code} ከእንግዲህ ኢሜይል አልፈልግም",
}
_NOT_MINE = {
    "en": "This is not mine: I did not order {code}",
    "am": "ይህ የእኔ አይደለም፦ {code}ን አላዘዝኩም",
}


def _with(words: str, code: str) -> str:
    if not is_order_code(code):
        raise ValueError("an order's code is needed")
    return words.replace("{code}", code)


def link_email(
    *, to: str, language: str, code: str, link: str, stop: str, not_mine: str, contact: str,
    origin: str, closed: str | None = None,
) -> OutgoingEmail:  # fmt: skip
    """The first one: the order's link; and when the shop answers, while it is closed."""
    subject, lines = _KEEP[language]
    return email_texts.guest_email(
        to=to, language=language, subject=_with(subject, code),
        before=[*(_with(line, code) for line in lines), *([closed] if closed else [])],
        buttons=[(order_email_texts.OPEN_ORDER[language], link)],
        after=[_YOURS_ALONE[language], _WHY[language]],
        ends=[(_with(_STOP[language], code), stop), (_with(_NOT_MINE[language], code), not_mine)],
        contact=contact, origin=origin,
    )  # fmt: skip


def news_email(
    *, to: str, language: str, template: str, params: Mapping[str, str], link: str, stop: str,
    not_mine: str, contact: str, origin: str,
) -> OutgoingEmail:  # fmt: skip
    """`params`: the order's code, and of goods for another town the day they arrive (D-180)."""
    code = params["order_code"]
    return email_texts.guest_email(
        to=to, language=language, subject=order_email_texts.subject(template, code, language),
        before=order_email_texts.lines(template, params, language),
        buttons=[(order_email_texts.OPEN_ORDER[language], link)],
        after=[_YOURS_ALONE[language], _WHY[language]],
        ends=[(_with(_STOP[language], code), stop), (_with(_NOT_MINE[language], code), not_mine)],
        contact=contact, origin=origin,
    )  # fmt: skip


def lost_email(
    *, to: str, language: str, orders: Sequence[tuple[str, str, str]], contact: str, origin: str
) -> OutgoingEmail:
    """`orders`: of each its code, its link, and the link that says "This is not mine"."""
    subject, why = _LOST[language]
    return email_texts.guest_email(
        to=to, language=language, subject=subject, before=[why],
        buttons=[(_with(_OPEN_ONE[language], code), link) for code, link, _ in orders],
        after=[_YOURS_ALONE[language]],
        ends=[(_with(_NOT_MINE[language], code), end) for code, _, end in orders],
        contact=contact, origin=origin,
    )  # fmt: skip
