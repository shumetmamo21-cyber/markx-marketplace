"""D-174: the link that went to a wrong address stops working at once, every other one of the guest
goes on, and a code for the door that could be seen becomes a new one. Every test here fails before
D-174."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from markx.delivery.models import Shipment
from markx.notifications.push import read_dev_push_outbox
from markx.orders.models import KeptChannel, KeptOrder
from markx.worker import outbox
from markx.worker.runner import run_once
from tests.api.test_d167_a_guest_keeps_the_order import (
    TG,
    Kept,
    _buttons,
    _end,
    _links,
    _mails,
    _press,
    _said,
)
from tests.api.test_telegram_linking import _message
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.standins.smtp import SmtpStandIn

pytestmark = pytest.mark.usefixtures("email_on")
WRONG, RIGHT = "wrong@example.com", "right@example.com"


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


def _go() -> None:
    for _ in range(2):
        run_once(datetime.now(UTC), outbox_limit=None)


def _of(link: str) -> dict[str, str]:
    return dict(parse_qsl(urlsplit(link).query))


def _page(order: Kept, link: dict[str, str]) -> Any:
    return ApiClient().get(order.route, params=link)


def _mail_link(standin: SmtpStandIn, to: str) -> dict[str, str]:
    links = _links(_mails(standin, to)[-1])
    return _of(next(url for url in links.values() if "/track/" in url))


def test_the_link_to_the_first_address_ends_and_every_other_goes_on(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    in_telegram = _of(_buttons(order.start())[f"Open order {order.code}"])
    assert order.by_email(WRONG).status_code == 200
    _go()
    wrong = _mail_link(mail_server, WRONG)
    assert _page(order, wrong).status_code == 200
    done = order.by_email(RIGHT)
    assert (done.status_code, done.json()["new_code"]) == (200, False)  # nothing is packed yet
    # At once, and for everything that the page behind it can do.
    assert error_code(_page(order, wrong)) == "tracking_link_invalid"
    assert ApiClient().get(f"{order.route}/keep", params=wrong).status_code == 404
    cancel = f"{order.route}/seller-orders/{order.part}/cancel"
    assert ApiClient().post(cancel, params=wrong).status_code == 404
    # The page that is open, a link that was copied, and the one in Telegram.
    for link in (order.link, in_telegram):
        assert _page(order, link).status_code == 200
    _go()
    right = _mail_link(mail_server, RIGHT)
    assert _page(order, right).status_code == 200
    assert right["signature"] != wrong["signature"]
    # Nobody makes one out of another.
    for version in (0, 1, 2):
        forged = {**wrong, "signature": f"m{version}-" + wrong["signature"].split("-", 1)[1]}
        assert _page(order, forged).status_code == 404
    plain = {**wrong, "signature": wrong["signature"].split("-", 1)[1]}
    assert _page(order, plain).status_code == 404


def test_the_code_for_the_door_becomes_a_new_one(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    order.start()
    assert order.by_email(WRONG).status_code == 200
    order.shop("confirm", "ready")
    _go()
    seen = _page(order, _mail_link(mail_server, WRONG)).json()["seller_orders"][0]["handover_code"]
    assert seen
    db.execute(text("update shipments set handover_attempts = 3"))
    db.commit()
    assert order.by_email(RIGHT).json()["new_code"] is True
    now_is = _page(order, order.link).json()["seller_orders"][0]["handover_code"]
    assert now_is
    assert now_is != seen
    db.rollback()
    # Wrong tries at the door stay counted.
    assert db.scalars(select(Shipment.handover_attempts)).one() == 3
    # Whoever has the order in Telegram hears of it.
    _go()
    told = [m["template"] for m in read_dev_push_outbox() if m["telegram_id"] == TG]
    assert told.count("order.handover_code_reissued") == 1
    # The shop hands over with the new one, and not with the old one.
    base = f"/seller/{bazaar.a_id}/orders/{order.part}"
    assert bazaar.a.post(f"{base}/dispatch", json={}).status_code == 200
    assert error_code(bazaar.a.post(f"{base}/handover", json={"code": seen})).startswith(
        "handover_code"
    )
    assert bazaar.a.post(f"{base}/handover", json={"code": now_is}).status_code == 200


def test_this_is_not_mine_ends_the_link_and_no_more_emails_does_not(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    assert order.by_email(WRONG).status_code == 200
    order.shop("confirm", "ready")
    _go()
    mail = _mails(mail_server, WRONG)[-1]
    wrong, links = _mail_link(mail_server, WRONG), _links(mail)
    before = _page(order, wrong).json()["seller_orders"][0]["handover_code"]
    stop = next(url for url in links.values() if "#s." in url)
    not_mine = next(url for url in links.values() if "#n." in url)
    assert _end(stop).status_code == 200
    assert _page(order, wrong).status_code == 200
    for _ in range(2):  # pressed twice, it is one new code
        assert _end(not_mine).status_code == 200
    assert _page(order, wrong).status_code == 404
    page = _page(order, order.link).json()
    assert page["seller_orders"][0]["handover_code"] not in (None, before)
    assert order.state()["new_code"] is True  # and the page says so, for as long as it is of use
    db.rollback()
    assert db.scalars(select(Shipment.code_version)).one() == 2
    # The guest still corrects the address on the page, and that link works.
    assert order.by_email(RIGHT).status_code == 200
    _go()
    assert _page(order, _mail_link(mail_server, RIGHT)).status_code == 200


def test_what_the_wrong_person_did_with_the_link_ends_with_it(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    assert order.by_email(WRONG).status_code == 200
    _go()
    wrong = _mail_link(mail_server, WRONG)
    state = ApiClient().get(f"{order.route}/keep", params=wrong).json()
    # From there nobody sends the order to another address.
    assert state["email_can_change"] is False
    other = ApiClient().post(
        f"{order.route}/keep/email", params=wrong, json={"email": "x@example.com", "language": "en"}
    )
    assert error_code(other) == "kept_email_from_an_email"
    # But into a Telegram, as every link lets one.
    start = parse_qs(urlsplit(state["telegram_link"]).query)["start"][0]
    said = _said(_message(f"/start {start}", TG + 5))
    theirs = _of(_buttons(said)[f"Open order {order.code}"])
    again = next(data for data in _buttons(said).values() if data.startswith("ks:"))
    assert _page(order, theirs).status_code == 200
    assert order.by_email(RIGHT).status_code == 200
    assert _page(order, theirs).status_code == 404
    assert order.code not in str(_press("kept", TG + 5))
    # Neither an old button nor the old link brings it back.
    _press(again.replace("ks:", "ka:"), TG + 5)
    assert order.code not in str(_said(_message(f"/start {start}", TG + 5)))
    order.shop("confirm")
    _go()
    assert [m for m in read_dev_push_outbox() if m["telegram_id"] == TG + 5] == []
    # The guest's own Telegram is free, and takes the order.
    assert order.state()["in_telegram"] is False
    mine = _of(_buttons(order.start())[f"Open order {order.code}"])
    assert _page(order, mine).status_code == 200


def test_a_link_in_an_email_takes_no_order_out_of_the_guests_telegram(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    assert order.by_email(WRONG).status_code == 200
    _go()
    state = ApiClient().get(f"{order.route}/keep", params=_mail_link(mail_server, WRONG)).json()
    start = parse_qs(urlsplit(state["telegram_link"]).query)["start"][0]
    order.start()
    assert order.code not in _said(_message(f"/start {start}", TG + 5))["text"]
    db.rollback()
    here = select(KeptOrder.telegram_id).where(KeptOrder.channel == KeptChannel.TELEGRAM.value)
    assert db.scalars(here).one() == TG
