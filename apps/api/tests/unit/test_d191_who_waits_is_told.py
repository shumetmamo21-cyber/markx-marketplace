"""D-191: Telegram said only "You have a new message from MarkX." of the steps of a team that somebody
waits for, and nothing of MarkX's fee where a shop accepts an order there."""

from __future__ import annotations

import json
import uuid

import pytest

from markx.core.brand import BRAND, BRAND_AM
from markx.notifications import texts
from markx.telegram_bot import keyboards

SHOP = str(uuid.uuid4())
STEPS = {
    "seller.member_added": ({"seller_id": SHOP}, f"seller/{SHOP}"),
    "seller.invitation_accepted": ({"seller_id": SHOP}, f"seller/{SHOP}/team"),
    "staff.invitation_accepted": ({}, "admin/staff"),
    "staff.invitation_confirmed": ({}, "admin/sign-in"),
}


@pytest.mark.parametrize("template", STEPS)
@pytest.mark.parametrize("language", ["en", "am"])
def test_a_step_of_a_team_is_said_in_telegram_with_the_way_to_it(
    template: str, language: str
) -> None:
    params, way = STEPS[template]
    said = texts.render_telegram(template, params, language)
    assert said != texts.GENERIC_TEXT[language]
    assert said.startswith({"en": f"{BRAND}: ", "am": f"{BRAND_AM}፦ "}[language])
    buttons = json.dumps(keyboards.for_notification(template, dict(params), language))
    assert f"/{language}/{way}" in buttons


def test_a_new_order_in_telegram_says_where_the_fee_stands() -> None:
    params = {"order_code": "MX-PTEQFQ"}
    said = {
        lang: texts.render_telegram("order.placed_for_seller", params, lang)
        for lang in ("en", "am")
    }
    assert f"The order's page says {BRAND}'s fee." in said["en"]
    assert f"የ{BRAND_AM} ክፍያው በትዕዛዙ ገጽ ላይ ይታያል።" in said["am"]
