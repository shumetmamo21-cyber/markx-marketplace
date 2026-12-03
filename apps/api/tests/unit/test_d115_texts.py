"""The words of a digital order (D-115): its notice before ordering, its two
messages, and the licence key in the buyer's Telegram message.

A key may go to Telegram only in the buyer's release message, one plain line
each, never in an SMS and never on a store's message. These fail on the code
before D-115: none of these words or rules exist there.
"""

from __future__ import annotations

import re
import uuid

import pytest

from markx.notifications import texts
from markx.orders import notice

CODE = "MX-7K3F9Q"
BUYER = {"order_id": str(uuid.uuid4()), "seller_order_id": str(uuid.uuid4()), "order_code": CODE}


def test_a_digital_order_has_its_own_notice_in_both_languages() -> None:
    assert set(notice.DIGITAL_TEXT) == {"en", "am"}
    assert set(notice.DIGITAL_TEXT["en"]) == set(notice.DIGITAL_TEXT["am"])
    for key in notice.DIGITAL_TEXT["en"]:
        placeholders = {
            lang: set(re.findall(r"\{(\w+)\}", notice.DIGITAL_TEXT[lang][key]))
            for lang in ("en", "am")
        }
        assert placeholders["en"] == placeholders["am"], key
        assert placeholders["en"] <= {"sellers", "hours", "minutes"}, key
    assert notice.DIGITAL_VERSION != notice.VERSION
    # The ordinary notice is unchanged (D-110's test checks its exact keys).
    assert "how_it_works" not in notice.TEXT["en"]


@pytest.mark.parametrize("template", ["order.digital_confirmed", "order.digital_released"])
def test_the_two_new_messages_carry_the_order_code_only(template: str) -> None:
    for lang in ("en", "am"):
        assert texts.placeholders(texts.ORDER_TEXTS[template][lang]) == {"code"}
        assert CODE in texts.render(template, BUYER, lang)


def test_the_buyers_release_message_carries_each_key_on_a_line_of_its_own() -> None:
    params = {**BUYER, texts.DIGITAL_KEY_PARAM: ["KEY-ONE", "KEY-TWO"]}
    words = texts.render_telegram("order.digital_released", params, "en")
    assert words.endswith("\nLicence key: KEY-ONE\nLicence key: KEY-TWO")
    assert texts.render_telegram("order.digital_released", params, "am").endswith(
        "\nየፈቃድ ቁልፍ፦ KEY-TWO"
    )
    # Never in an SMS: the order code alone.
    assert "KEY-ONE" not in texts.render("order.digital_released", params, "en")
    # Keys too long to fit stay on the order page.
    long_keys = {**BUYER, texts.DIGITAL_KEY_PARAM: ["K" * 400, "L" * 400]}
    assert texts.render_telegram("order.digital_released", long_keys, "en") == (
        texts.ORDER_TEXTS["order.digital_released"]["en"].replace("{code}", CODE)
    )


@pytest.mark.parametrize(
    ("template", "params"),
    [
        # Any other message, a store's message, or one with product names.
        ("order.payment_recorded", {**BUYER, texts.DIGITAL_KEY_PARAM: ["KEY"]}),
        (
            "order.digital_released",
            {**BUYER, "seller_id": str(uuid.uuid4()), texts.DIGITAL_KEY_PARAM: ["KEY"]},
        ),
        ("order.digital_released", {"order_code": CODE, texts.DIGITAL_KEY_PARAM: ["KEY"]}),
        # Only plain one-line keys.
        ("order.digital_released", {**BUYER, texts.DIGITAL_KEY_PARAM: ["A\nB"]}),
        ("order.digital_released", {**BUYER, texts.DIGITAL_KEY_PARAM: ["A\u2028B"]}),
        ("order.digital_released", {**BUYER, texts.DIGITAL_KEY_PARAM: ["   "]}),
        ("order.digital_released", {**BUYER, texts.DIGITAL_KEY_PARAM: []}),
        ("order.digital_released", {**BUYER, texts.DIGITAL_KEY_PARAM: "KEY"}),
        ("order.digital_released", {**BUYER, texts.DIGITAL_KEY_PARAM: ["x" * 501]}),
    ],
)
def test_a_key_goes_nowhere_else(template: str, params: dict[str, object]) -> None:
    with pytest.raises(texts.UnsafeText):
        texts.render_telegram(template, params, "en")
