"""The bot's buttons (D-102).

A button's data names one action and one seller order id, at most 37 bytes
(Telegram allows 64). It is never trusted: the server checks the person, the
store, the role and the order again when the button is pressed, exactly as the
website does (`markx.telegram_bot.service`).

Links open MarkX itself, inside Telegram or in the browser (`_link`, D-202). The buyer's "order placed" message opens the secure
tracking link made for it (D.14, C-10: no sign-in, never the handover code);
later updates, and every seller message, open the order page, which needs the
person to be signed in, so the link alone shows nothing.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import date
from typing import Any

from markx.core.codes import is_order_code
from markx.core.config import get_config
from markx.core.ethiopian import day_in_words
from markx.inside import links
from markx.notifications import post_texts, question_texts, shop_texts, staff_texts, step_texts
from markx.telegram_bot.texts import DECLINE_REASONS, lang_of, say

# o: open one order, a: accept, d: decline (choose a reason), dr: decline with
# reason n, r: packed and ready, x: on its way, y: on its way with the rider of the last time
# (D-164); inbox and checkin take no id.
CALLBACK = re.compile(
    r"(?P<verb>o|a|d|r|x|y):(?P<id>[0-9a-f]{32})"
    r"|dr:(?P<reason>[0-9]):(?P<rid>[0-9a-f]{32})"
    # w: a shop goes away, or is back (D-171): to choose, on which day, or now.
    r"|w:(?P<shop>[0-9a-f]{32})(?::(?P<when>[0-9]{8}|now))?"
    # h: a shop is open on a day of rest for everybody (D-184).
    r"|h:(?P<open_shop>[0-9a-f]{32}):(?P<open_day>[0-9]{8})"
    # l: a shop's price list as a message of its own, in the person's language or in the one named,
    # of all products or of one category; m: which one to choose from (D-188).
    r"|l:(?P<list_shop>[0-9a-f]{32})(?::(?P<list_language>am|en))?(?::(?P<list_group>[0-9a-f]{12}))?"
    r"|m:(?P<lists_of>[0-9a-f]{32})"
    # s: what one of many shops sells; p: a page of the shops to choose from (D-192).
    r"|s:(?P<offers_of>[0-9a-f]{32})|p:(?P<shops_page>[0-9]{1,3})"
    # z: the sizes of a product and how many there are; zl, zm: one less, one more (D-209).
    r"|z(?P<by>[lm])?:(?P<size>[0-9a-f]{32})"
    # n: no piece of it is left but those that orders hold; q: yes, this low price is meant (D-212).
    r"|n:(?P<none_left>[0-9a-f]{32})"
    r"|q:(?P<priced>[0-9a-f]{32}):(?P<santim>[1-9][0-9]{0,11}):(?P<before>[1-9][0-9]{0,11})"
    # b: for which of several shops somebody brings posts (D-210).
    r"|b:(?P<posts_for>[0-9a-f]{32})"
    r"|(?P<word>inbox|checkin|away)"
)
MAX_CALLBACK_BYTES = 64
Button = dict[str, Any]
# The languages of a price list, the first one first.
LANGUAGES = ("am", "en")
# The lists that the staff's morning message leads to one by one: the most urgent.
LIST_BUTTONS = 6
# And the message about orders at night, to so many of them.
ORDER_BUTTONS = 8

# The tracking link as the API issues it (`orders.issue_tracking_link`).
_TRACKING_PATH = re.compile(
    r"/api/v1/track/([0-9a-f-]{36})(\?expires=[0-9]{1,12}&signature=[A-Za-z0-9_-]{43})"
)

_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")

# Seller templates whose message carries Accept and Decline (S-07).
ANSWER_TEMPLATES = frozenset({"order.placed_for_seller", "order.approaching_response_deadline"})

# What MarkX decided about a shop's application (D-156).
APPLICATION_TEMPLATES = frozenset(
    {"seller.application_approved", "seller.application_rejected", "seller.documents_requested"}
)


# D-195: where each of these is read or answered, below the shop's own page.
OF_THE_SHOP = {
    "seller.suspended": "", "seller.reinstated": "", "seller.verification_level_changed": "",
    "seller.paper_refused": "/documents", "seller.payout_account_changed": "/payout", "review.received_for_seller": "/reviews",
    "offer.removed_by_staff": "/offers", "offer.restored_by_staff": "/offers",
}  # fmt: skip
# A digital item is paid for on the site alone, never inside Telegram (D-204).
PAID_ON_THE_SITE = frozenset({"order.digital_confirmed", "order.digital_not_received"})
IN_THE_MESSAGES = frozenset({"report.resolved", "invitation.not_confirmed"})


def _button(key: str, language: str, data: str) -> Button:
    assert len(data.encode()) <= MAX_CALLBACK_BYTES
    return {"text": say(key, language), "callback_data": data}


# Never inside Telegram: the staff area, which has a sign-in of its own (D-101).
_ONLY_IN_THE_BROWSER = re.compile(r"admin(?:[/?#].*)?", re.DOTALL)


def _link(key: str, language: str, path: str) -> Button:
    """To a page of MarkX: inside Telegram once the bot is prepared for it (D-202), else, and always
    for staff, in the browser."""
    language, text = lang_of(language), say(key, language)
    if not _ONLY_IN_THE_BROWSER.fullmatch(path) and links.bot() is not None:
        return {"text": text, "web_app": {"url": links.entry(language, path)}}
    origin = get_config().public_origin.rstrip("/")
    return {"text": text, "url": f"{origin}/{language}/{path}".rstrip("/")}


def _in_the_browser(key: str, language: str, path: str) -> Button:
    """To a page that cannot do inside Telegram what the message asks for."""
    origin = get_config().public_origin.rstrip("/")
    return {"text": say(key, language), "url": f"{origin}/{lang_of(language)}/{path}"}


def keyed_page(text: str, url: str) -> Button:
    """To a page that its own link opens, without signing in (an order without an account): Telegram
    opens that very page, and the link stands in no other address (D-108)."""
    return {"text": text, **({"web_app": {"url": url}} if links.bot() else {"url": url})}


def _list(language: str, key: str, path: str) -> Button:
    """To one list of the staff area, by its name there."""
    link = _link("btn_staff", language, f"admin/{path}")
    return {**link, "text": staff_texts.LISTS[key][lang_of(language)]}


def markup(rows: list[list[Button]]) -> dict[str, Any] | None:
    rows = [row for row in rows if row]
    return {"inline_keyboard": rows} if rows else None


def own_order(language: str, order_id: uuid.UUID, text: str) -> Button:
    """To one order of somebody who buys (D-206)."""
    return {**_link("btn_open", language, f"orders/{order_id}"), "text": text}


def start_row(language: str) -> list[Button]:
    """MarkX itself, the first thing under the bot's first answer (D-211)."""
    return [_link("btn_start", language, "")]


def my_orders_row(language: str) -> list[Button]:
    return [_link("btn_my_orders", language, "orders")]


def buyer_rows(language: str) -> list[list[Button]]:
    """Where a buyer goes from the bot (D-200)."""
    return [
        [_link("btn_my_orders", language, "orders")],
        [_link("btn_search", language, ""), _link("btn_help", language, "help")],
    ]


def inbox_button(language: str) -> Button:
    return _button("btn_inbox", language, "inbox")


def checkin_button(language: str) -> Button:
    return _button("btn_checkin", language, "checkin")


def away_shop(seller_id: uuid.UUID, name: str) -> Button:
    return {"text": name[:60], "callback_data": f"w:{seller_id.hex}"}


def away_again(language: str, seller_id: uuid.UUID) -> Button:
    return _button("btn_away_again", language, f"w:{seller_id.hex}")


def away_day(seller_id: uuid.UUID, day: date, language: str) -> Button:
    return {
        "text": day_in_words(day, lang_of(language)),
        "callback_data": f"w:{seller_id.hex}:{day:%Y%m%d}",
    }


def back_button(language: str, seller_id: uuid.UUID) -> Button:
    return _button("btn_we_are_back", language, f"w:{seller_id.hex}:now")


def open_shop_link(language: str) -> Button:
    return _link("btn_open_shop", language, "selling")


def hours_link(language: str, seller_id: uuid.UUID) -> Button:
    return _link("btn_hours", language, f"seller/{seller_id}/hours")


def price_list_rows(language: str, shops: Sequence[tuple[uuid.UUID, str]]) -> list[list[Button]]:
    """Under /offers: one press for the price list of a shop, and one for another way to have it."""
    rows = []
    for seller_id, name in shops:
        first = _button("btn_price_list", language, f"l:{seller_id.hex}")
        if len(shops) > 1:
            first["text"] = say("btn_price_list_of", language, shop=name[:60])
        rows += [[first], [_button("btn_price_list_more", language, f"m:{seller_id.hex}")]]
    return rows


def shops_to_choose(
    language: str, shops: Sequence[tuple[uuid.UUID, str]], page: int, *, more: bool
) -> list[list[Button]]:
    """One button for each shop, and one for the next page of them."""
    rows = [
        [{"text": name[:60], "callback_data": f"s:{seller_id.hex}"}] for seller_id, name in shops
    ]
    return [*rows, [_button("btn_more_shops", language, f"p:{page + 1}")] if more else []]


def all_shops_button(language: str) -> Button:
    return _button("btn_all_shops", language, "p:0")


def price_list_languages(language: str, seller_id: uuid.UUID) -> list[Button]:
    return [_button(f"btn_list_{one}", language, f"l:{seller_id.hex}:{one}") for one in LANGUAGES]


def price_list_group(
    language: str, seller_id: uuid.UUID, key: str, name: str, count: int
) -> Button:
    data = f"l:{seller_id.hex}:{lang_of(language)}:{key}"
    assert len(data.encode()) <= MAX_CALLBACK_BYTES
    return {
        "text": say("btn_list_group", language, group=name[:60], count=count),
        "callback_data": data,
    }


def price_list_link(language: str, seller_id: uuid.UUID) -> Button:
    return _link("btn_open", language, f"seller/{seller_id}/price-list")


def questions_link(language: str, seller_id: uuid.UUID) -> Button:
    return _link("btn_questions", language, f"seller/{seller_id}/questions")


def seller_order_link(language: str, seller_id: uuid.UUID, seller_order_id: uuid.UUID) -> Button:
    return _link("btn_open", language, f"seller/{seller_id}/orders/{seller_order_id}")


def open_order(language: str, seller_order_id: uuid.UUID, label: str) -> Button:
    return {"text": label, "callback_data": f"o:{seller_order_id.hex}"}


def answer_row(language: str, seller_order_id: uuid.UUID) -> list[Button]:
    return [
        _button("btn_accept", language, f"a:{seller_order_id.hex}"),
        _button("btn_decline", language, f"d:{seller_order_id.hex}"),
    ]


def ready_row(language: str, seller_order_id: uuid.UUID) -> list[Button]:
    return [_button("btn_ready", language, f"r:{seller_order_id.hex}")]


def sent_row(language: str, seller_order_id: uuid.UUID) -> list[Button]:
    return [_button("btn_sent", language, f"x:{seller_order_id.hex}")]


def sent_on_web_row(
    language: str, seller_id: uuid.UUID, seller_order_id: uuid.UUID
) -> list[Button]:
    return [_link("btn_sent_on_web", language, f"seller/{seller_id}/orders/{seller_order_id}")]


def same_rider_row(language: str, seller_order_id: uuid.UUID) -> list[Button]:
    return [_button("btn_sent_same", language, f"y:{seller_order_id.hex}")]


def reason_rows(language: str, seller_order_id: uuid.UUID) -> list[list[Button]]:
    return [
        [_button(key, language, f"dr:{n}:{seller_order_id.hex}")]
        for n, key in enumerate(DECLINE_REASONS)
    ] + [[_button("btn_back", language, f"o:{seller_order_id.hex}")]]


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def for_notification(template: str, params: dict[str, Any], language: str) -> dict[str, Any] | None:
    """The buttons under a pushed notification, or None."""
    seller_id, seller_order_id = (
        _uuid(params.get("seller_id")),
        _uuid(params.get("seller_order_id")),
    )
    if seller_id is not None and seller_order_id is not None:
        rows = []
        if template in ANSWER_TEMPLATES:
            rows.append(answer_row(language, seller_order_id))
        rows.append(
            [inbox_button(language), seller_order_link(language, seller_id, seller_order_id)]
        )
        return markup(rows)
    if template == staff_texts.NEWS:
        # D-146: to the lists it speaks of, behind the staff's own sign-in. Nothing here
        # decides anything.
        about = {str(one.get("kind")) for one in params.get("news") or []}
        rows = []
        if about & {"shop_applied", "shop_came_back"}:
            rows.append([_list(language, "applications", "sellers")])
        if about - {"shop_applied", "shop_came_back"}:
            rows.append([_list(language, "problems", "problems")])
        return markup(rows)
    if template in step_texts.TEMPLATES:
        # D-190: the message in MarkX, which says who it was, and the page to act on. Whoever was
        # taken off or switched off is led to no page that is closed to them.
        read = [_link("btn_who", language, "account?show=messages")]
        if template in step_texts.YOU:
            return markup([read])
        page = (
            _link("btn_team", language, f"seller/{seller_id}/team")
            if seller_id is not None
            else _link("btn_staff", language, "admin/staff")
        )
        return markup([read, [page]])
    if template == staff_texts.WAITING:
        return markup(
            [
                [_list(language, str(one["key"]), str(one["path"]))]
                for one in (params.get("lists") or [])[:LIST_BUTTONS]
            ]
            + [[_link("btn_staff", language, "admin")]]
        )
    if template in (staff_texts.ORDER, staff_texts.ORDERS_AT_NIGHT):
        # D-165: to each order it speaks of, on the staff's orders desk.
        codes = dict.fromkeys(str(one.get("code")) for one in params.get("orders") or [])
        rows = [
            [{**_link("btn_staff", language, f"admin/orders?code={code}"),
              "text": say("btn_order", language, code=code)}]
            for code in list(codes)[:ORDER_BUTTONS] if is_order_code(code)
        ]  # fmt: skip
        if template == staff_texts.ORDERS_AT_NIGHT:
            rows.append([{**_link("btn_staff", language, "admin/orders?show=all"), "text": say("btn_all_orders", language)}])  # fmt: skip
        return markup(rows)
    if template == "seller.weekly_report":
        # Only where there is something to check (D-206).
        if params.get("prices_to_confirm") == 0:
            return (
                markup([[_link("btn_open", language, f"seller/{seller_id}")]])
                if seller_id
                else None
            )
        return markup([[checkin_button(language)]])
    if template == "seller.invitation_accepted" and seller_id is not None:
        return markup([[_link("btn_team", language, f"seller/{seller_id}/team")]])
    if template == "seller.member_added" and seller_id is not None:
        return markup([[_link("btn_open", language, f"seller/{seller_id}")]])
    if template == "staff.invitation_accepted":
        return markup([[_link("btn_staff", language, "admin/staff")]])
    if template == "staff.invitation_confirmed":
        return markup([[_link("btn_staff", language, "admin/sign-in")]])
    if template.startswith("seller.prices_") and seller_id is not None:
        # D-139: one press keeps every product, or brings it back.
        return markup(
            [
                [_button("btn_checkin_prices", language, "checkin")],
                [_link("btn_offers", language, f"seller/{seller_id}/offers")],
            ]
        )
    if template == question_texts.ASKED and seller_id is not None:
        return markup([[questions_link(language, seller_id)]])
    if template in question_texts.TEMPLATES and _SLUG.fullmatch(
        str(params.get("product_slug") or "")
    ):
        # The product's page, with the question and what other shops ask for it (D-172).
        return markup([[_link("btn_open", language, f"p/{params['product_slug']}#questions")]])
    if template == "seller.away_unanswered" and seller_id is not None:
        # D-171: back with one press.
        return markup([[back_button(language, seller_id)], [hours_link(language, seller_id)]])
    if template == post_texts.BROUGHT and seller_id is not None:
        return markup([[_link("btn_posts", language, f"seller/{seller_id}/posts")]])
    if template == "seller.back_open" and seller_id is not None:
        return markup(
            [
                [_button("btn_checkin_prices", language, "checkin")],
                [_link("btn_offers", language, f"seller/{seller_id}/offers")],
            ]
        )
    if template in (shop_texts.WAITED, shop_texts.STOPPED, shop_texts.GOES_ON):
        return markup([[inbox_button(language)]])
    if template == shop_texts.REST_DAY and seller_id is not None:
        # D-184: one press says that it is open all the same.
        day = date.fromisoformat(str(params["day"]))
        return markup(
            [
                [_button("btn_we_are_open", language, f"h:{seller_id.hex}:{day:%Y%m%d}")],
                [hours_link(language, seller_id)],
            ]
        )
    if template in APPLICATION_TEMPLATES and seller_id is not None:
        # The shop's own page, which says what was decided and what to do (D-159).
        return markup([[_link("btn_open", language, f"seller/{seller_id}")]])
    if template in ("review.hidden", "review.shown_again"):
        return markup([[_link("btn_open", language, "reviews")]])
    if template == "seller.product_declined":
        return markup([[_link("btn_open", language, "account?show=messages")]])
    slug = str(params.get("product_slug") or "")
    if template in ("seller.product_added", "seller.product_merged") and _SLUG.fullmatch(slug):
        # D-195: where the shop says its price for it.
        return markup(
            [[_link("btn_open", language, f"seller/{seller_id}/offers/new?product={slug}")]]
        )
    bill_id = _uuid(params.get("bill_id"))
    if template.startswith("bill.") and seller_id is not None and bill_id is not None:
        # The bill itself: how much, where to pay, and "I have paid" (D-175). It asks to sign in.
        return markup([[_link("btn_bill", language, f"seller/{seller_id}/bills/{bill_id}")]])
    if template == "seller.payment_details_changed" and seller_id is not None:
        return markup([[_link("btn_open", language, f"seller/{seller_id}/buyers-pay")]])
    if template == "request.added" and _SLUG.fullmatch(str(params.get("product_slug") or "")):
        # The product somebody asked for (D-140): everybody may see it.
        return markup([[_link("btn_open", language, f"p/{params['product_slug']}")]])
    if template == "request.not_yet":
        return markup([[_link("btn_open", language, "account?show=messages")]])
    if template == "auth.deletion_asked":
        return markup([[_link("btn_open", language, "delete-account")]])
    if template.startswith("auth."):
        # The person's own sign-in settings, where they can act (D-130). The
        # page asks them to sign in.
        return markup([[_link("btn_open", language, "account?show=security")]])
    order_id = _uuid(params.get("order_id"))
    tracking = _TRACKING_PATH.fullmatch(str(params.get("tracking_path") or ""))
    if order_id is not None and tracking is not None and tracking.group(1) == str(order_id):
        # The order placed (C-10): the buyer's secure tracking link, which opens
        # without signing in and never shows the handover code (D.14). It was
        # made for this message; it expires on its own (`TRACKING_LINK_SECONDS`). Inside
        # Telegram its buyer is signed in, and reads the whole order.
        if links.bot() is not None:
            return markup([[_link("btn_open", language, f"orders/{order_id}")]])
        return markup(
            [[_link("btn_open", language, f"track/{tracking.group(1)}{tracking.group(2)}")]]
        )
    if order_id is not None and template.startswith(("order.", "dispute.")):
        if template in PAID_ON_THE_SITE:
            return markup([[_in_the_browser("btn_open", language, f"orders/{order_id}")]])
        # The buyer's order page (C-10); it asks them to sign in.
        return markup([[_link("btn_open", language, f"orders/{order_id}")]])
    if template in OF_THE_SHOP and seller_id is not None:
        return markup([[_link("btn_open", language, f"seller/{seller_id}{OF_THE_SHOP[template]}")]])
    if template in IN_THE_MESSAGES:
        return markup([[_link("btn_open", language, "account?show=messages")]])
    if template == "review.seller_replied":
        return markup([[_link("btn_open", language, "reviews")]])
    return None
