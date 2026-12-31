"""D-161: the rider gets a link for one delivery (blueprint S-15): what to take, where to bring
it, what is to be paid, and two answers. Every test here fails on the code before D-161."""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.core.brand import BRAND, BRAND_AM
from markx.delivery import rider_links
from markx.delivery.models import RiderLink, Shipment, TrackingEvent
from markx.notifications.models import Notification, Outbox
from markx.orders.models import OrderStatusEvent
from markx.telegram_bot import rider_link as bot_message
from tests.api.test_d107_release1_features import _upload
from tests.api.test_fulfilment import _dispatched_alpha, _mine, _part, _two_seller_order
from tests.api.test_telegram_bot import OWNER_TG, _connect, _drain, _member, _press, _pushed
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, add_to_team_by_number, checkout, staff_client

LINK = re.compile(r"http://testserver/am/rider#([0-9a-f]{64})")
ENDED = (404, "rider_link_ended")


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _said(answer: Any) -> tuple[int, str]:
    return answer.status_code, error_code(answer)


class Road:
    """Alpha's part of an order, on its way with a rider who has the link."""

    def __init__(self, bazaar: Bazaar) -> None:
        self.bazaar = bazaar
        self.buyer, self.order, self.part, self.code = _dispatched_alpha(bazaar)
        self.base = f"/seller/{bazaar.a_id}/orders/{self.part}"
        self.wrong = "000000" if self.code != "000000" else "111111"
        self.rider = ApiClient()
        self.token = self.link()

    def link(self) -> str:
        shown = self.bazaar.a.get(f"{self.base}/rider-link")
        assert shown.status_code == 200, shown.text
        match = LINK.fullmatch(shown.json()["url"])
        assert match, shown.text
        return match.group(1)

    def look(self, token: str | None = None, lang: str = "am") -> Any:
        return self.rider.post(f"/rider/look?lang={lang}", json={"token": token or self.token})

    def hand_over(self, code: str | None = None, press: str | None = None) -> Any:
        return self.rider.post(
            "/rider/handed-over",
            json={
                "token": self.token,
                "code": code or self.code,
                "press": press or str(uuid.uuid4()),
            },
        )

    def did_not_work(self, reason: str = "rider_nobody_there") -> Any:
        return self.rider.post("/rider/did-not-work", json={"token": self.token, "reason": reason})

    def status(self) -> str:
        return str(self.bazaar.a.get(self.base).json()["status"])

    def attempts_left(self) -> int:
        return int(self.bazaar.a.get(self.base).json()["handover_attempts_left"])


@pytest.fixture
def road(bazaar: Bazaar) -> Road:
    return Road(bazaar)


def _nothing_about_the_buyer(road: Road, answer: Any) -> None:
    address = _mine(road.buyer, road.order["id"])["address"]
    assert answer.json().get("delivery") is None
    for key in ("recipient_name", "phone", "phone2", "landmark", "driver_notes"):
        if address.get(key):
            assert str(address[key]) not in answer.text, key


# -- the link and what it shows ----------------------------------------------------------------


def test_whoever_sends_the_parcel_has_a_link_that_stands_in_no_table(
    road: Road, db: DbSession
) -> None:
    shown = road.bazaar.a.get(f"{road.base}/rider-link").json()
    assert shown["state"] == "open"
    assert shown["opened_at"] is None
    row = db.scalars(select(RiderLink)).one()
    assert row.expires_at - row.created_at == timedelta(hours=72)
    assert row.made_by == "seller"
    # The words that go with it name the shop and the order, and nobody.
    assert "Alpha" in shown["words"]
    assert road.order["code"] in shown["words"]
    _names_nobody(road, shown["words"])
    # The token is derived: no table, no notification and no message holds it.
    everything = " ".join(
        str(db.execute(text(f'select array_agg(t::text) from "{table}" t')).scalar())
        for table in ("rider_links", "outbox", "notifications", "audit_log", "shipments")
    )
    assert road.token not in everything
    assert rider_links.token(row) == road.token


def _names_nobody(road: Road, words: str) -> None:
    address = _mine(road.buyer, road.order["id"])["address"]
    for key in ("recipient_name", "phone", "landmark"):
        assert str(address[key]) not in words


def test_the_rider_sees_what_the_errand_needs_and_nothing_the_shop_does_not_see(
    road: Road, db: DbSession
) -> None:
    for lang in ("am", "en"):
        seen = road.look(lang=lang)
        assert seen.status_code == 200, seen.text
        body = seen.json()
        shop = road.bazaar.a.get(f"{road.base}?lang={lang}").json()
        assert set(body) == {"state", "order_code", "shop", "expires_at", "delivery"}
        assert body["state"] == "open"
        assert body["shop"] == {"name": "Alpha", "phone": shop_phone(road, lang)}
        errand = body["delivery"]
        assert [(i["title"], i["variant_label"], i["quantity"]) for i in errand["items"]] == [
            (i["title"], i["variant_label"], i["quantity"]) for i in shop["items"]
        ]
        buyer = shop["buyer"]
        assert errand["buyer"] == {
            "name": buyer["recipient_name"], "phone": buyer["phone"], "phone2": buyer["phone2"],
        }  # fmt: skip
        assert (errand["landmark"], errand["notes"]) == (buyer["landmark"], buyer["driver_notes"])
        assert errand["area"] == shop["delivery_area"][f"area_name_{lang}"]
        assert (errand["to_pay_santim"], errand["paid"]) == (shop["total_santim"], False)
        assert errand["payment_method"] == shop["payment_method"]
        # Neither the code, nor a map point that the buyer did not give (D-164), nor what the shop earns, nor another shop's part.
        for never in (road.code, "latitude", "fee", "Beta", str(bazaar_beta(road))):
            assert never not in seen.text, never
    assert road.bazaar.a.get(f"{road.base}/rider-link").json()["opened_at"] is not None


def shop_phone(road: Road, lang: str) -> str:
    mine = road.buyer.get(f"/me/orders/{road.order['id']}?lang={lang}").json()
    return str(_part(mine, "alpha")["seller_contact"]["phone"])


def bazaar_beta(road: Road) -> str:
    return str(_part(road.order, "beta")["id"])


def test_staff_who_send_a_parcel_can_pass_the_link_on_and_it_is_written_down(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _, order = _two_seller_order(bazaar)
    part = _part(order, "alpha")["id"]
    base = f"/seller/{bazaar.a_id}/orders/{part}"
    assert bazaar.a.post(f"{base}/confirm").status_code == 200
    assert bazaar.a.post(f"{base}/ready").status_code == 200
    desk = f"/admin/orders/seller-orders/{part}"
    assert bazaar.staff.post(f"{desk}/rider-link").json()["state"] == "none"
    assert bazaar.staff.post(f"{desk}/dispatch", json={}).status_code == 200
    shown = bazaar.staff.post(f"{desk}/rider-link").json()
    # The same link that the shop has.
    assert shown["url"] == bazaar.a.get(f"{base}/rider-link").json()["url"]
    assert db.scalars(select(RiderLink.made_by)).all() == ["staff"]
    logged = db.scalars(select(AuditLog).where(AuditLog.action == "rider_link.shown")).all()
    assert [row.target_id for row in logged] == [part]
    support = staff_client(db, "0911000261", StaffRole.SUPPORT)
    assert support.post(f"{desk}/rider-link").status_code == 403
    assert buyer.post(f"{desk}/rider-link").status_code in (401, 403)


def test_only_roles_that_may_reach_the_buyer_have_the_link(road: Road, db: DbSession) -> None:
    for number, role, may in (
        ("0911000262", "orders", True), ("0911000263", "manager", True),
        ("0911000264", "catalogue", False), ("0911000265", "finance", False),
    ):  # fmt: skip
        add_to_team_by_number(db, road.bazaar.a_id, number, role)
        member = ApiClient()
        member.sign_in(number)
        for ask in (member.get, member.post, member.delete):
            status = ask(f"{road.base}/rider-link").status_code
            assert (status in (200, 201)) is may, (role, status)
    other = f"/seller/{road.bazaar.b_id}/orders/{road.part}/rider-link"
    assert road.bazaar.b.get(other).status_code == 404
    assert road.bazaar.b.post(other).status_code == 404


def test_the_photo_of_the_gate_comes_while_the_parcel_is_on_its_way(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address_id = bazaar.buyer()
    assert _upload(buyer, address_id).status_code == 200
    add_to_cart(buyer, bazaar.a128["id"], 1)
    order = checkout(buyer, address_id, {"alpha": "seller_rider"}).json()
    base = f"/seller/{bazaar.a_id}/orders/{order['seller_orders'][0]['id']}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{base}/{step}", json={}).status_code == 200
    match = LINK.fullmatch(bazaar.a.get(f"{base}/rider-link").json()["url"])
    assert match is not None
    rider, token = ApiClient(), {"token": match.group(1)}
    assert rider.post("/rider/look", json=token).json()["delivery"]["has_gate_photo"] is True
    photo = rider.post("/rider/gate-photo", json=token)
    assert (photo.status_code, photo.headers["content-type"]) == (200, "image/webp")
    assert photo.headers["cache-control"] == "no-store"
    viewed = db.scalars(select(AuditLog).where(AuditLog.action == "gate_photo.viewed")).one()
    assert viewed.after["seller_order_id"] == order["seller_orders"][0]["id"]
    assert "rider_link_id" in viewed.after
    did = {**token, "reason": "rider_wrong_address"}
    assert rider.post("/rider/did-not-work", json=did).status_code == 200
    assert _said(rider.post("/rider/gate-photo", json=token)) == ENDED


def test_without_a_photo_of_the_gate_there_is_none(road: Road) -> None:
    assert road.look().json()["delivery"]["has_gate_photo"] is False
    answer = road.rider.post("/rider/gate-photo", json={"token": road.token})
    assert _said(answer) == (404, "gate_photo_not_available")


# -- "Handed over" ------------------------------------------------------------------------------


def test_the_right_code_does_what_it_does_when_the_shop_types_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Two orders, one handed over by the shop and one by the rider: the same but for who."""
    road = Road(bazaar)
    other = Road(bazaar)
    done = road.hand_over()
    assert (done.status_code, done.json()["state"]) == (200, "handed_over")
    _nothing_about_the_buyer(road, done)
    assert (
        other.bazaar.a.post(f"{other.base}/handover", json={"code": other.code}).status_code == 200
    )

    def left(one: Road) -> dict[str, Any]:
        part = _part(_mine(one.buyer, one.order["id"]), "alpha")
        shipment = db.scalars(
            select(Shipment).where(Shipment.seller_order_id == uuid.UUID(one.part))
        ).one()
        told = db.scalars(
            select(Notification.template).where(
                Notification.params["seller_order_id"].astext == one.part
            )
        ).all()
        return {
            "status": part["status"], "code": part["handover_code"],
            "problem": part["can_report_problem"], "confirm": part["can_confirm_received"],
            "window": part["problem_window_ends_at"] is not None,
            "shipment": (shipment.status, shipment.delivered_at is not None),
            "moves": [(e["from_status"], e["to_status"]) for e in part["events"]],
            "told": Counter(t for t in told if "rider" not in t),
        }  # fmt: skip

    db.rollback()
    assert left(road) == left(other)
    # The order's own history and the parcel's say who it was.
    for one, who in ((road, "rider"), (other, "seller")):
        part = _part(_mine(one.buyer, one.order["id"]), "alpha")
        assert part["events"][-1]["actor_type"] == who
        assert part["shipment"]["events"][-1]["source"] == who
        assert bazaar.a.get(one.base).json()["events"][-1]["actor_type"] == who
        desk = bazaar.staff.get(f"/admin/orders/{one.order['code']}").json()
        assert _part(desk, "alpha")["events"][-1]["actor_type"] == who
    # The payment stays with the shop, which is told; no payment is written down.
    assert _part(_mine(road.buyer, road.order["id"]), "alpha")["paid_at"] is None
    assert _told_the_shop(db, road.part) == ["order.rider_handed_over_for_seller"]
    assert _told_the_shop(db, other.part) == []
    assert bazaar.a.get(f"{other.base}/rider-link").json()["state"] == "over"


def _told_the_shop(db: DbSession, part: str) -> list[str]:
    db.rollback()
    return list(
        db.scalars(
            select(Notification.template).where(
                Notification.params["seller_order_id"].astext == part,
                Notification.template.like("order.rider%"),
            )
        )
    )


def test_wrong_codes_count_with_the_shops_and_the_way_out_is_the_same(road: Road) -> None:
    wrong = road.hand_over(road.wrong)
    assert _said(wrong) == (409, "handover_code_wrong")
    assert wrong.json()["error"]["details"] == {"attempts_left": 4}
    assert (
        error_code(road.bazaar.a.post(f"{road.base}/handover", json={"code": road.wrong}))
        == "handover_code_wrong"
    )
    assert road.attempts_left() == 3
    assert road.look().json()["delivery"]["attempts_left"] == 3
    assert _said(road.hand_over(road.wrong)) == (409, "handover_code_wrong")
    assert _said(road.hand_over(road.wrong)) == (409, "handover_code_wrong")
    assert _said(road.hand_over(road.wrong)) == (409, "handover_code_locked")
    # Now the right one is refused too, for both.
    assert _said(road.hand_over()) == (409, "handover_code_locked")
    assert (
        error_code(road.bazaar.a.post(f"{road.base}/handover", json={"code": road.code}))
        == "handover_code_locked"
    )
    desk = f"/admin/orders/seller-orders/{road.part}/reissue-code"
    assert road.bazaar.staff.post(desk, json={"reason": "The buyer rang"}).status_code == 200
    # The rider's link goes on; the buyer's page has the new code.
    fresh = _part(_mine(road.buyer, road.order["id"]), "alpha")["handover_code"]
    assert fresh != road.code
    assert road.hand_over(fresh).json()["state"] == "handed_over"


def test_the_same_press_sent_again_is_not_counted_again(road: Road) -> None:
    press = str(uuid.uuid4())
    for _ in range(4):
        again = road.hand_over(road.wrong, press)
        assert _said(again) == (409, "handover_code_wrong")
        assert again.json()["error"]["details"] == {"attempts_left": 4}
    assert road.attempts_left() == 4
    # Another code with the same number is a try of its own; so is the same code pressed anew.
    another = "222222" if road.code != "222222" else "333333"
    assert road.hand_over(another, press).json()["error"]["details"] == {"attempts_left": 3}
    assert road.hand_over(road.wrong).json()["error"]["details"] == {"attempts_left": 2}
    # The last one locks, and says so once more when it is sent again.
    road.hand_over(road.wrong)
    last = str(uuid.uuid4())
    for _ in range(2):
        assert _said(road.hand_over(road.wrong, last)) == (409, "handover_code_locked")


def test_what_was_done_once_is_never_done_twice(road: Road, db: DbSession) -> None:
    """The answer was lost and the rider presses again; or a page that stood open says something
    else afterwards."""
    for _ in range(3):
        done = road.hand_over()
        assert (done.status_code, done.json()["state"]) == (200, "handed_over")
    assert road.did_not_work().json()["state"] == "handed_over"
    assert road.hand_over(road.wrong).json()["state"] == "handed_over"
    assert road.look().json()["state"] == "handed_over"
    db.rollback()
    moves = db.scalars(
        select(OrderStatusEvent.to_status).where(
            OrderStatusEvent.seller_order_id == uuid.UUID(road.part)
        )
    ).all()
    assert Counter(moves)["delivered"] == 1
    assert "delivery_failed" not in moves
    assert _told_the_shop(db, road.part) == ["order.rider_handed_over_for_seller"]
    assert db.scalars(select(Shipment.handover_attempts)).all().count(0) == 2


def test_ten_presses_at_once_hand_over_once(road: Road, db: DbSession) -> None:
    def press(number: int) -> str:
        one = ApiClient()
        body = {"token": road.token, "code": road.code, "press": str(uuid.uuid4())}
        if number % 3 == 0:
            return str(one.post("/rider/did-not-work", json={
                "token": road.token, "reason": "rider_nobody_there"}).json()["state"])  # fmt: skip
        return str(one.post("/rider/handed-over", json=body).json()["state"])

    with ThreadPoolExecutor(max_workers=10) as side_by_side:
        states = set(side_by_side.map(press, range(10)))
    assert len(states) == 1  # whichever came first
    events = db.scalars(select(TrackingEvent.status).where(TrackingEvent.source == "rider")).all()
    assert len(events) == 1
    assert len(_told_the_shop(db, road.part)) == 1


# -- "It did not work" --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reason",
    ["rider_nobody_there", "rider_wrong_address", "rider_not_wanted", "rider_something_else"],
)
def test_a_reason_counts_like_the_shops_own_and_the_shop_hears_at_once(
    road: Road, db: DbSession, reason: str
) -> None:
    done = road.did_not_work(reason)
    assert (done.status_code, done.json()["state"]) == (200, "not_delivered")
    _nothing_about_the_buyer(road, done)
    assert road.did_not_work(reason).json()["state"] == "not_delivered"
    shop = road.bazaar.a.get(road.base).json()
    assert shop["status"] == "delivery_failed"
    assert shop["shipment"]["failure_reason"] == reason
    assert (shop["events"][-1]["actor_type"], shop["events"][-1]["reason"]) == ("rider", reason)
    assert _told_the_shop(db, road.part) == ["order.rider_did_not_deliver_for_seller"]
    templates = Counter(db.scalars(select(Notification.template)))
    # The buyer once, in words that say who said it (D-164), and nothing in the shop's name.
    assert templates["order.delivery_failed_by_rider"] == 1
    assert templates["order.delivery_failed"] == 0
    assert road.buyer.get(f"/me/orders/{road.order['id']}").json()  # and is asked (D-134)
    assert _part(_mine(road.buyer, road.order["id"]), "alpha")["received"] is not None


def test_only_the_four_reasons_and_only_six_digits(road: Road) -> None:
    assert road.did_not_work("the dog").status_code == 422
    assert road.hand_over("12345").status_code == 422
    assert road.status() == "out_for_delivery"


def test_sent_again_there_is_a_new_link_and_the_old_one_stays_what_it_was(road: Road) -> None:
    road.did_not_work()
    assert _said(road.bazaar.a.post(f"{road.base}/rider-link")) == (409, "order_not_on_its_way")
    assert road.bazaar.a.post(f"{road.base}/dispatch", json={}).status_code == 200
    old, new = road.token, road.link()
    assert new != old
    assert road.look(new).json()["state"] == "open"
    seen = road.look(old)
    assert seen.json()["state"] == "not_delivered"
    _nothing_about_the_buyer(road, seen)
    road.token = old
    assert road.hand_over().json()["state"] == "not_delivered"
    assert road.status() == "out_for_delivery"
    road.token = new
    assert road.hand_over().json()["state"] == "handed_over"


# -- when it ends -------------------------------------------------------------------------------


def test_a_new_link_ends_the_one_before_and_the_shop_ends_it_when_it_wants(
    road: Road, db: DbSession
) -> None:
    made = road.bazaar.a.post(f"{road.base}/rider-link")
    assert made.status_code == 201
    old, road.token = road.token, road.link()
    assert road.token != old
    assert _said(road.look(old)) == ENDED
    assert road.look().status_code == 200
    ended = road.bazaar.a.delete(f"{road.base}/rider-link")
    assert (ended.json()["state"], ended.json()["url"], ended.json()["words"]) == (
        "withdrawn", None, None,
    )  # fmt: skip
    for answer in (road.look(), road.hand_over(), road.did_not_work()):
        assert _said(answer) == ENDED
    assert road.status() == "out_for_delivery"
    # Without a link everything goes on as before.
    assert road.bazaar.a.post(f"{road.base}/handover", json={"code": road.code}).status_code == 200
    actions = db.scalars(select(AuditLog.action).where(AuditLog.action.like("rider_link.%"))).all()
    assert sorted(actions) == ["rider_link.ended", "rider_link.made"]


@pytest.mark.parametrize("done", [False, True])
def test_after_72_hours_it_opens_nothing(road: Road, db: DbSession, done: bool) -> None:
    if done:
        road.hand_over()
    earlier = datetime.now(UTC) - timedelta(hours=72, seconds=1)
    db.execute(
        update(RiderLink).values(created_at=earlier, expires_at=earlier + timedelta(hours=72))
    )
    db.commit()
    for answer in (road.look(), road.hand_over(), road.did_not_work()):
        assert _said(answer) == ENDED
    if not done:
        assert road.bazaar.a.get(f"{road.base}/rider-link").json()["state"] == "expired"
        assert road.bazaar.a.post(f"{road.base}/rider-link").json()["state"] == "open"


def test_a_delivery_that_ends_without_the_rider_shows_nothing_about_the_buyer(road: Road) -> None:
    failed = {"reason": "The phone was off"}
    assert road.bazaar.a.post(f"{road.base}/delivery-failed", json=failed).status_code == 200
    seen = road.look()
    assert seen.json()["state"] == "over"
    _nothing_about_the_buyer(road, seen)
    assert road.hand_over().json()["state"] == "over"
    assert road.did_not_work().json()["state"] == "over"
    assert road.status() == "delivery_failed"
    # Nor once the goods are back on the shelf.
    back = {"reason": "Back in the shop"}
    assert road.bazaar.a.post(f"{road.base}/return", json=back).status_code == 200
    assert road.look().json()["state"] == "over"


def test_a_token_that_never_was_gets_the_same_answer_and_tries_are_counted(road: Road) -> None:
    stranger = ApiClient()
    never = {"token": "0" * 64}
    assert _said(stranger.post("/rider/look", json=never)) == ENDED
    assert stranger.post("/rider/look", json={"token": "x"}).status_code == 422
    answers = Counter(stranger.post("/rider/look", json=never).status_code for _ in range(125))
    assert answers[429] > 0
    # Somebody else's tries from the same network do not stop a rider with a link.
    assert road.look().status_code == 200


def test_neither_a_collected_nor_a_digital_order_has_a_link(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _, order = _two_seller_order(bazaar)
    part = _part(order, "beta")["id"]
    base = f"/seller/{bazaar.b_id}/orders/{part}"
    assert bazaar.b.post(f"{base}/confirm").status_code == 200
    assert bazaar.b.post(f"{base}/ready").status_code == 200
    assert bazaar.b.get(f"{base}/rider-link").json()["state"] == "none"
    assert _said(bazaar.b.post(f"{base}/rider-link")) == (409, "order_not_on_its_way")
    code = _part(_mine(buyer, order["id"]), "beta")["handover_code"]
    assert bazaar.b.post(f"{base}/handover", json={"code": code}).status_code == 200
    assert db.scalars(select(RiderLink)).all() == []


def test_the_database_holds_one_open_link_for_a_delivery(road: Road, db: DbSession) -> None:
    shipment = db.scalars(select(RiderLink.shipment_id)).one()
    now = datetime.now(UTC)
    # Goods that travel to another town have a link for as many days as that takes (D-180); within
    # one town it lasts for 72 hours, as `test_d180_all_of_ethiopia.py` says.
    too_long = now + timedelta(days=31, hours=1)
    for change in ({}, {"expires_at": too_long, "ended_at": now, "ended": "over"}):
        values: dict[str, Any] = {
            "id": uuid.uuid4(), "shipment_id": shipment, "token_hash": b"x" * 32,
            "made_by": "seller", "created_at": now, "expires_at": now + timedelta(hours=1), **change,
        }  # fmt: skip
        with pytest.raises(IntegrityError):
            db.execute(insert(RiderLink).values(**values))
        db.rollback()


def test_the_link_stands_in_no_log(road: Road, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        road.look()
        road.hand_over(road.wrong)
        road.rider.post("/rider/look", json={"token": road.token, "x": 1})
        road.hand_over()
    said = json.dumps([{**vars(r), "args": str(r.args), "exc_info": None} for r in caplog.records],
                      default=str)  # fmt: skip
    assert "/api/v1/rider/look" in said
    for secret in (road.token, road.code, road.wrong):
        assert secret not in said


def test_the_buyers_shared_link_says_that_it_was_the_rider_but_not_why(road: Road) -> None:
    path = _mine(road.buyer, road.order["id"])["tracking_path"].removeprefix("/api/v1")
    road.did_not_work("rider_not_wanted")
    seen = ApiClient().get(path)
    assert _part(seen.json(), "alpha")["events"][-1]["actor_type"] == "rider"
    assert "rider_not_wanted" not in seen.text


# -- in the bot ----------------------------------------------------------------------------------


def _packed(bazaar: Bazaar) -> dict[str, Any]:
    buyer, _, order = _two_seller_order(bazaar)
    base = f"/seller/{bazaar.a_id}/orders/{_part(order, 'alpha')['id']}"
    assert bazaar.a.post(f"{base}/confirm").status_code == 200
    assert bazaar.a.post(f"{base}/ready").status_code == 200
    order["buyer"] = buyer
    return order


@pytest.mark.usefixtures("telegram_linking")
@pytest.mark.parametrize("language", ["am", "en"])
def test_after_on_its_way_the_bot_sends_what_the_shop_forwards(
    bazaar: Bazaar, db: DbSession, language: str
) -> None:
    _connect(db, A_PHONE, OWNER_TG, language)
    order = _packed(bazaar)
    part = uuid.UUID(_part(order, "alpha")["id"])
    card = _press(OWNER_TG, f"x:{part.hex}")
    assert ("forward it" if language == "en" else "ያስተላልፉለት") in card["text"]
    assert "/rider#" not in json.dumps(card)
    _drain()
    (sent,) = _pushed(OWNER_TG, "rider.link_to_forward")
    match = LINK.search(sent["text"])
    assert match is not None
    # Both languages, whoever forwards it; the shop and the order; nobody's name.
    for words in ("Alpha", order["code"], f"{BRAND_AM}፦ ከ", f"{BRAND}: a delivery from"):
        assert words in sent["text"]
    address = _mine(order["buyer"], order["id"])["address"]
    for key in ("recipient_name", "phone", "landmark"):
        assert str(address[key]) not in sent["text"]
    assert ApiClient().post("/rider/look", json={"token": match.group(1)}).json()["state"] == "open"
    # The outbox kept only which link and for whom.
    rows = db.scalars(select(Outbox).where(Outbox.topic == bot_message.TOPIC)).all()
    assert [set(row.payload) for row in rows] == [{"rider_link_id", "user_id"}]
    # Telegram delivers the same press again: no second message.
    _drain()
    assert len(_pushed(OWNER_TG, "rider.link_to_forward")) == 1


@pytest.mark.usefixtures("telegram_linking")
def test_the_bot_sends_no_link_that_ended_or_to_somebody_who_left(
    bazaar: Bazaar, db: DbSession
) -> None:
    helper = _member(db, bazaar.a_id, "0911000266", "orders", OWNER_TG)
    order = _packed(bazaar)
    part = _part(order, "alpha")["id"]
    _press(OWNER_TG, f"x:{uuid.UUID(part).hex}")
    assert bazaar.a.delete(f"/seller/{bazaar.a_id}/orders/{part}/rider-link").status_code == 200
    _drain()
    assert _pushed(OWNER_TG, "rider.link_to_forward") == []
    second = _part(_packed(bazaar), "alpha")["id"]
    _press(OWNER_TG, f"x:{uuid.UUID(second).hex}")
    db.execute(
        text("update seller_members set is_active = false where user_id = :who"), {"who": helper.id}
    )
    db.commit()
    _drain()
    assert _pushed(OWNER_TG, "rider.link_to_forward") == []


@pytest.mark.usefixtures("telegram_linking")
def test_the_shop_hears_in_telegram_what_the_rider_said(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, A_PHONE, OWNER_TG, "en")
    failed, handed = Road(bazaar), Road(bazaar)
    failed.did_not_work("rider_not_wanted")
    handed.hand_over()
    _drain()
    said = {line["template"]: line for line in _pushed(OWNER_TG) if "rider" in line["template"]}
    assert set(said) == {
        "order.rider_did_not_deliver_for_seller", "order.rider_handed_over_for_seller",
    }  # fmt: skip
    text_ = said["order.rider_did_not_deliver_for_seller"]["text"]
    assert failed.order["code"] in text_
    assert "could not hand over" in text_


# -- with the shop at the same moment ------------------------------------------------------------


@pytest.mark.parametrize("shop_does", ["handover", "failed", "new link", "end link"])
def test_the_rider_and_the_shop_at_the_same_moment(
    road: Road, db: DbSession, shop_does: str
) -> None:
    """Both press at once, again and again: one of them does it, nobody waits for ever, and it
    is done once."""

    def shop(_: int) -> int:
        a, base = road.bazaar.a, road.base
        return int({
            "handover": lambda: a.post(f"{base}/handover", json={"code": road.code}),
            "failed": lambda: a.post(f"{base}/delivery-failed", json={"reason": "Nobody"}),
            "new link": lambda: a.post(f"{base}/rider-link"),
            "end link": lambda: a.delete(f"{base}/rider-link"),
        }[shop_does]().status_code)  # fmt: skip

    def rider(_: int) -> int:
        body = {"token": road.token, "code": road.code, "press": str(uuid.uuid4())}
        return int(ApiClient().post("/rider/handed-over", json=body).status_code)

    with ThreadPoolExecutor(max_workers=8) as side_by_side:
        asked = [side_by_side.submit(who, n) for n in range(4) for who in (shop, rider)]
        codes = {one.result(timeout=60) for one in asked}
    assert codes <= {200, 201, 404, 409}
    db.rollback()
    moves = Counter(
        db.scalars(
            select(OrderStatusEvent.to_status).where(
                OrderStatusEvent.seller_order_id == uuid.UUID(road.part)
            )
        )
    )
    assert moves["delivered"] + moves["delivery_failed"] <= 1
    assert db.scalars(select(RiderLink).where(RiderLink.ended_at.is_(None))).all() == [] or (
        shop_does == "new link" and moves["delivered"] == 0
    )


def test_the_shop_reads_whether_its_rider_has_opened_it_and_not_that_it_looked_itself(
    road: Road,
) -> None:
    for own in (road.bazaar.a, road.bazaar.staff):
        assert own.post("/rider/look", json={"token": road.token}).status_code == 200
    assert road.bazaar.a.get(f"{road.base}/rider-link").json()["opened_at"] is None
    # A sign-in on the rider's phone that is not in order stops nobody.
    road.buyer.send_csrf = False
    seen = road.buyer.post("/rider/look", json={"token": road.token})
    assert seen.status_code == 200, seen.text
    assert road.bazaar.a.get(f"{road.base}/rider-link").json()["opened_at"] is not None
