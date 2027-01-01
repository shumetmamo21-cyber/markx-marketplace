"""D-166: news of an order go by email to whoever no message in Telegram reaches. Every test here
fails on the code before D-166."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.core import settings_store
from markx.core.brand import BRAND, NOW
from markx.core.ids import uuid7
from markx.core.security import keyed_hash
from markx.notifications import delivery, email, order_email, order_email_texts, reach, texts
from markx.notifications.email import EmailErrorCode
from markx.notifications.models import (
    EmailPurpose,
    EmailRecord,
    Notification,
    NotificationDelivery,
    Outbox,
)
from markx.notifications.push import (
    PushErrorCode,
    PushSendError,
    PushStatus,
    _no_chat,
    read_dev_push_outbox,
)
from markx.notifications.service import notify
from markx.ops import checks
from markx.orders import service
from markx.orders.models import SellerOrder
from markx.sellers.models import SellerMember
from markx.worker import outbox
from markx.worker.outbox import drain
from tests.api.test_d115_digital import KEY, Bought, _digital
from tests.api.test_d132_paying_for_a_digital_item import _not_received, _say_paid
from tests.api.test_d165_i_see_every_order import _as_it_stands, _order, _shop
from tests.api.test_telegram_linking import _message, _webhook
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import TEST_BOT_USERNAME, TEST_WEBHOOK_SECRET, ApiClient
from tests.factories import address_body, join_team, say_where_buyers_pay
from tests.standins.smtp import SmtpStandIn

BUYER, SHOP = "buyer@example.com", "shop@example.com"
ETHIOPIC = re.compile("[\u1200-\u137f]")
# A buyer's own words and numbers (`factories.address_body`), never in an email.
PRIVATE = [
    str(address_body("x")[key]) for key in ("recipient_name", "landmark") if address_body("x")[key]
]


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    made = Bazaar(db, stock=60)
    _work()  # what the shops were told while they opened
    return made


def _user(db: DbSession, phone: str) -> User:
    db.rollback()
    user = db.scalar(select(User).where(User.phone == f"+251{phone[1:]}"))
    assert user is not None
    return user


def _set(db: DbSession, phone: str, address: str | None = None, **values: Any) -> User:
    """Somebody's email address, confirmed unless told, and what else stands on the account."""
    user = _user(db, phone)
    given: dict[str, Any] = {"language": "en", **values}
    if address is not None:
        given = {
            "email": address,
            "email_confirmed_at": func.now(),
            "password_hash": "x" * 40,
            "password_changed_at": func.now(),
            **given,
        }
    if given.get("telegram_id"):
        given |= {"bound_telegram_id": given["telegram_id"], "telegram_linked_at": func.now()}
    db.execute(update(User).where(User.id == user.id).values(**given))
    db.commit()
    return _user(db, phone)


def _buyers_phone(order: dict[str, Any]) -> str:
    phone = order["buyer"].get("/me").json()["phone"]
    return "0" + str(phone).removeprefix("+251")


def _with_addresses(db: DbSession, bazaar: Bazaar, **buyer: Any) -> dict[str, Any]:
    """An order of a buyer and a shop, neither with Telegram, both with a confirmed address."""
    _set(db, A_PHONE, SHOP)
    order = _order(bazaar)
    _set(db, _buyers_phone(order), BUYER, **buyer)
    return order


def _work(now: datetime | None = None) -> None:
    """What the worker does in its next passes: an email is asked for in the first of them."""
    for after in range(3):
        report = drain(now and now + timedelta(seconds=after), limit=None)
        assert report.failed == 0


def _mails(standin: SmtpStandIn, to: str) -> list[str]:
    return [str(one.message["Subject"]) for one in standin.taken if one.recipient == to]


def _by_email(db: DbSession, template: str | None = None) -> list[tuple[str, str, str | None]]:
    db.rollback()
    return [
        (row.template, row.status, row.reason)
        for row in db.scalars(
            select(NotificationDelivery)
            .where(NotificationDelivery.channel == "email")
            .order_by(NotificationDelivery.created_at, NotificationDelivery.id)
        )
        if template in (None, row.template)
    ]


def _telegram_says(
    monkeypatch: pytest.MonkeyPatch, *answers: tuple[PushErrorCode, PushStatus]
) -> list[str]:
    """Telegram's answers, one after the other; the last one stays."""
    asked: list[str] = []

    class Refuses:
        provider = "stand-in"

        def send(self, *, template: str, **_: Any) -> None:
            code, status = answers[min(len(asked), len(answers) - 1)]
            asked.append(template)
            raise PushSendError(code, status=status)

    monkeypatch.setattr("markx.worker.outbox.get_push_sender", lambda: Refuses())
    return asked


NO, PERHAPS = PushStatus.FAILED, PushStatus.UNKNOWN


# -- the way of one order --------------------------------------------------------------------------


def test_a_buyer_and_a_shop_without_telegram_hear_of_one_order_from_the_beginning_to_the_door(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = _with_addresses(db, bazaar)
    code = order["code"]
    _work()
    assert _mails(email_on, SHOP) == [f"{BRAND}: New order {code}: please answer"]
    assert _mails(email_on, BUYER) == [f"{BRAND}: Your order {code} was sent to the shop"]
    _shop(bazaar, order, "confirm")
    _work()
    _shop(bazaar, order, "ready", "dispatch")
    _work()
    door = order["buyer"].get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    _shop(bazaar, order, "delivery-failed")
    _work()
    assert _mails(email_on, BUYER)[1:] == [
        f"{BRAND}: The shop accepted order {code}",
        f"{BRAND}: Order {code} is on the way",
        f"{BRAND}: The delivery of order {code} did not succeed",
    ]
    assert order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{order['part']}/received", json={"got_it": False}
    ).status_code in (200, 204)

    assert door["handover_code"]
    for one in email_on.taken:
        said = f"{one.message['Subject']}\n{one.part('plain')}\n{one.part('html')}"
        for secret in [*PRIVATE, door["handover_code"], "+2519", "091155"]:
            assert secret not in said, secret
        # One button, to the order; the page asks whoever is not signed in to sign in.
        links = set(re.findall(r'href="([^"]+)"', one.part("html")))
        where = (
            f"/en/orders/{order['id']}"
            if one.recipient == BUYER
            else f"/en/seller/{bazaar.a_id}/orders/{order['part']}"
        )
        assert links == {f"{order_email.get_config().public_origin}{where}"}
        assert not ETHIOPIC.search(said)
    # The shop's own products, as in Telegram (F-26).
    assert "Products: " in email_on.taken[0].part("plain")


def test_a_shop_hears_of_what_the_buyer_and_the_rider_did(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = _with_addresses(db, bazaar)
    gone = order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{order['part']}/cancel", json={"reason": None}
    )
    assert gone.status_code == 200, gone.text
    _work()
    # The new order was cancelled before anybody heard of it: that alone is said.
    assert _mails(email_on, SHOP) == [f"{BRAND}: The buyer cancelled order {order['code']}"]
    assert _by_email(db, "order.placed_for_seller") == [
        ("order.placed_for_seller", "skipped", "no_longer_true")
    ]


def test_it_comes_in_the_persons_own_language_alone(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = _with_addresses(db, bazaar, language="am")
    _work()
    (mail,) = [one for one in email_on.taken if one.recipient == BUYER]
    assert mail.message["Subject"] == f"{BRAND}: ትዕዛዝዎ {order['code']} ወደ ሱቁ ተልኳል"
    said = mail.part("plain")
    assert "ሱቁ መልስ እንደሰጠ እዚህ ይነገርዎታል።" in said
    assert "/am/orders/" in said
    assert "/en/" not in said
    # But for MarkX's own name, the link and the code there is no Latin word in it.
    words = re.sub(rf"http\S+|{NOW.short}-\w+|{BRAND}", "", said)
    assert not re.search("[A-Za-z]{2,}", words), words


# -- who gets it -----------------------------------------------------------------------------------


def test_in_a_shop_everybody_who_may_answer_orders_and_nobody_else(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    helper, phone = ApiClient(), "0911777001"
    helper.sign_in(phone)
    join_team(bazaar.a, bazaar.a_id, helper)
    helper_id = _set(db, phone, "helper@example.com").id
    for role, heard in (("orders", 1), ("catalogue", 1), ("manager", 2)):
        db.execute(update(SellerMember).where(SellerMember.user_id == helper_id).values(role=role))
        db.commit()
        _with_addresses(db, bazaar)
        _work()
        db.execute(update(User).where(User.email == BUYER).values(email=f"gone-{role}@example.com"))
        db.commit()
        assert len(_mails(email_on, "helper@example.com")) == heard, role
    assert len(_mails(email_on, SHOP)) == 3
    # Somebody who left the shop meanwhile hears nothing of it.
    _with_addresses(db, bazaar)
    db.execute(
        update(SellerMember).where(SellerMember.user_id == helper_id).values(is_active=False)
    )
    db.commit()
    _work()
    assert len(_mails(email_on, "helper@example.com")) == 2


@pytest.mark.parametrize("why", ["not_confirmed", "no_address", "email_off", "blocked"])
def test_whoever_cannot_be_reached_by_email_reads_it_in_markx(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    order = _order(bazaar)
    phone = _buyers_phone(order)
    if why != "no_address":
        _set(db, phone, BUYER, **({"email_confirmed_at": None} if why == "not_confirmed" else {}))
    if why == "blocked":
        _set(db, phone, status="blocked")
    if why == "email_off":
        config = delivery.get_config().model_copy(update={"email_smtp_server": None})
        monkeypatch.setattr(delivery, "get_config", lambda: config)
    _work()
    assert email_on.taken == []
    db.rollback()
    assert "order.placed" in [n.template for n in db.scalars(select(Notification))]


# -- Telegram or email, never both, never twice -------------------------------------------------------


def test_whoever_has_telegram_gets_it_there_and_no_email(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    _set(db, A_PHONE, SHOP, telegram_id=501)
    order = _order(bazaar)
    _set(db, _buyers_phone(order), BUYER, telegram_id=502)
    _work()
    assert {m["telegram_id"] for m in read_dev_push_outbox()} == {501, 502}
    # A shop's new order alone goes every way that its people have (D-203).
    assert _mails(email_on, BUYER) == []
    assert _mails(email_on, SHOP) == [f"{BRAND}: New order {order['code']}: please answer"]
    assert _by_email(db) == [("order.placed_for_seller", "accepted", None)]
    gone = order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{order['part']}/cancel", json={"reason": None}
    )
    assert gone.status_code == 200, gone.text
    _work()
    assert "order.cancelled_by_buyer" in {m["template"] for m in read_dev_push_outbox()}
    assert len(email_on.taken) == 1


@pytest.mark.parametrize(
    "code",
    [PushErrorCode.RECIPIENT_BLOCKED, PushErrorCode.CHAT_NOT_FOUND, PushErrorCode.AUTH_FAILED],
)
def test_when_telegram_says_no_it_goes_by_email_once(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch,
    code: PushErrorCode,
) -> None:  # fmt: skip
    asked = _telegram_says(monkeypatch, (code, NO))
    _set(db, A_PHONE, SHOP, telegram_id=501)
    _order(bazaar)
    _work()
    _work()
    assert asked == ["order.placed_for_seller"]
    assert len(_mails(email_on, SHOP)) == 1
    # Only a no to this one person says something about them.
    refused = _user(db, A_PHONE).telegram_refused_at is not None
    assert refused == (code is not PushErrorCode.AUTH_FAILED)
    # The next news asks Telegram first again.
    _order(bazaar)
    _work()
    assert (len(asked), len(_mails(email_on, SHOP))) == (2, 2)


def test_telegrams_own_words_for_somebody_who_never_pressed_start() -> None:
    said = b'{"ok":false,"error_code":400,"description":"Bad Request: chat not found"}'
    assert _no_chat(400, said)
    assert not _no_chat(400, b'{"description":"Bad Request: BUTTON_URL_INVALID"}')
    assert not _no_chat(403, said)


@pytest.mark.parametrize(
    ("answers", "emails"),
    [
        # It may have gone out: never a second one, whatever Telegram says later.
        ([(PushErrorCode.TIMEOUT, PERHAPS)], 0),
        ([(PushErrorCode.TIMEOUT, PERHAPS), (PushErrorCode.CONNECTION_FAILED, NO)], 0),
        ([(PushErrorCode.CONNECTION_LOST, PERHAPS), (PushErrorCode.CONNECTION_FAILED, NO)], 0),
        ([(PushErrorCode.MALFORMED_RESPONSE, PERHAPS), (PushErrorCode.AUTH_FAILED, NO)], 0),
        # But a Telegram that refuses this person took nothing a moment before either.
        ([(PushErrorCode.TIMEOUT, PERHAPS), (PushErrorCode.RECIPIENT_BLOCKED, NO)], 1),
        ([(PushErrorCode.CONNECTION_FAILED, NO)], 1),
    ],
)
def test_never_in_telegram_and_by_email(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch,
    answers: list[tuple[PushErrorCode, PushStatus]], emails: int,
) -> None:  # fmt: skip
    # To the buyer: a shop's new order goes both ways on purpose (D-203).
    _telegram_says(monkeypatch, *answers)
    order = _order(bazaar)
    _set(db, _buyers_phone(order), BUYER, telegram_id=502)
    _as_it_stands(db, order, response_deadline=datetime.now(UTC) + timedelta(hours=9))
    now = datetime.now(UTC)
    for _ in range(delivery.MAX_DELIVERY_ATTEMPTS + 2):
        now += timedelta(hours=1)
        _work(now)
    assert len(_mails(email_on, BUYER)) == emails


def test_a_worker_that_stops_in_the_middle_never_sends_it_twice(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Crash(BaseException):
        pass

    order = _with_addresses(db, bazaar)
    sent: list[str] = []
    real = email.send_reserved

    def dies(record_id: uuid.UUID, sender: Any, message: Any) -> None:
        real(record_id, sender, message)
        sent.append(message.to)
        raise Crash

    monkeypatch.setattr(email, "send_reserved", dies)
    # The shop's is asked for with the order (D-203), the buyer's once Telegram did not take it: the
    # worker stops over each of them, in passes of their own.
    stopped = 0
    for _ in range(4):
        try:
            drain(limit=None)
        except Crash:
            stopped += 1
    assert stopped == 2
    monkeypatch.setattr(email, "send_reserved", real)
    _work(datetime.now(UTC) + outbox.retry_delay(1))
    assert sorted(sent) == sorted([BUYER, SHOP])
    assert (len(_mails(email_on, SHOP)), len(_mails(email_on, BUYER))) == (1, 1)
    assert {(s, r) for _, s, r in _by_email(db)} == {("unknown", "interrupted")}
    assert order


# -- only what is still true -----------------------------------------------------------------------------


@pytest.mark.parametrize("why", ["over", "answered", "moved_on"])
def test_news_that_is_no_longer_of_use_is_not_sent(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, why: str
) -> None:
    order = _with_addresses(db, bazaar)
    if why == "over":
        _as_it_stands(db, order, response_deadline=datetime.now(UTC) - timedelta(seconds=1))
    else:
        _shop(bazaar, order, "confirm")
    if why == "moved_on":
        _shop(bazaar, order, "ready", "dispatch")
    _work()
    assert _mails(email_on, SHOP) == []
    placed = f"{BRAND}: Your order {order['code']} was sent to the shop"
    accepted = f"{BRAND}: The shop accepted order {order['code']}"
    on_the_way = f"{BRAND}: Order {order['code']} is on the way"
    assert (
        _mails(email_on, BUYER)
        == {"over": [placed], "answered": [accepted], "moved_on": [on_the_way]}[why]
    )


def test_the_shop_is_reminded_while_it_can_still_answer(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    # MarkX's hours, for a shop that has said none: none means day and night. A shop that is closed
    # now is reminded when it opens (D-171), and this runs at any hour.
    for hour in ("orders.business_open_hour", "orders.business_close_hour"):
        settings_store.set_setting(db, hour, 9)
    db.commit()
    order = _with_addresses(db, bazaar)
    _work()
    now = datetime.now(UTC)
    _as_it_stands(
        db, order, response_deadline=now + timedelta(minutes=4), created_at=now - timedelta(hours=1)
    )
    assert service.remind_approaching_deadline(db) == 1
    db.commit()
    _work()
    assert _mails(email_on, SHOP)[1:] == [
        f"{BRAND}: Order {order['code']} still waits for your answer"
    ]
    said = email_on.taken[-1].part("plain")
    assert "Tap" not in said  # there is no button under an email
    assert "expires soon" in said


def test_every_news_says_when_it_is_of_use(db: DbSession) -> None:
    """Whatever may go by email has a place where it is true, or is an answer that stays true."""
    answers = {
        "dispute.decided_for_seller", "order.refunded_for_seller", "dispute.decided", "order.refunded", "order.decided_delivered",
        "order.decided_not_delivered", "order.ended_by_staff", "order.talk", "order.talk_for_seller",
        "order.digital_ended_unpaid", texts.DIGITAL_KEY_TEMPLATE,
        "order.problem_settled", "order.problem_settled_for_seller",
    }  # fmt: skip
    # Where the order stands, or where its problem does (D-176).
    when = {*order_email._WHILE, *order_email._AT_STAGE}
    assert when | answers == set(order_email_texts.TEMPLATES)
    assert not when & answers
    # An order that is gone says nothing.
    gone = {"seller_order_id": str(uuid.uuid4()), "order_id": str(uuid.uuid4())}
    for template in order_email_texts.TEMPLATES:
        assert not order_email.still_true(db, template, gone, datetime.now(UTC)), template


# -- the words -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "am"])
def test_an_email_says_what_the_message_in_telegram_says(language: str) -> None:
    code = "MX-7K3F9Q"
    for template in sorted(order_email_texts.TEMPLATES):
        params = {"order_code": code, "seller_order_id": str(uuid.uuid4())}
        subject = order_email_texts.subject(template, code, language)
        said = " ".join(order_email_texts.lines(template, params, language))
        assert (code in subject, code in said) == (True, True), template
        assert "{" not in subject + said, template
        assert bool(ETHIOPIC.search(subject + said)) == (language == "am"), template
        there = texts.render_telegram(template, params, language)
        if "Tap " not in there and "ይጫኑ" not in there:
            assert said[1:] in there, template
        else:
            assert template in order_email_texts._NOT_TELEGRAMS_WORDS
            assert not re.search("Tap|ይጫኑ", said)


def test_the_key_of_a_digital_product_is_never_in_an_email(
    db: DbSession, email_on: SmtpStandIn
) -> None:
    bazaar = Bazaar(db)
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911000999")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"], phone="0911555077")
    _set(db, "0911555077", BUYER)
    assert bought.pay(digital_keys={bought.item_id: KEY}).status_code == 200
    _work()
    subjects = _mails(email_on, BUYER)
    assert any("Your digital item for order" in s for s in subjects), subjects
    for one in email_on.taken:
        assert KEY not in one.part("plain") + one.part("html")
    dump = " ".join(str(row.payload) for row in db.scalars(select(Outbox)))
    assert KEY not in dump


# -- how many ---------------------------------------------------------------------------------------------


def _used(db: DbSession, purpose: EmailPurpose, count: int, user: User) -> None:
    now = datetime.now(UTC)
    for _ in range(count):
        db.add(
            EmailRecord(
                id=uuid7(), purpose=purpose.value, user_id=user.id,
                email_ref=keyed_hash("account-email", "x"), status="accepted", created_at=now,
                completed_at=now,
            )
        )  # fmt: skip
    db.commit()


def test_a_forgotten_password_always_has_its_place(bazaar: Bazaar, db: DbSession) -> None:
    """New accounts, notices and news of orders together, each up to its own end, leave an eighth of
    the day's emails; and new accounts leave the part for orders."""
    part = email.parts(db)
    assert (part.total, part.orders, part.other_order_news) == (399, 120, 72)
    assert (part.confirmations, part.notices) == (180, 50)
    user, now = _user(db, A_PHONE), datetime.now(UTC)
    other = _user(db, _buyers_phone(_order(bazaar)))
    _used(db, EmailPurpose.CONFIRM, part.confirmations, other)
    assert not email.has_room(db, EmailPurpose.CONFIRM, now)
    assert email.has_room(db, EmailPurpose.ORDER, now)
    _used(db, EmailPurpose.ORDER, part.orders, user)
    _used(db, EmailPurpose.NOTICE, part.notices, user)
    assert not email.has_room(db, EmailPurpose.ORDER, now, first=True)
    assert email.has_room(db, EmailPurpose.RESET, now)
    # They take no place among the links of the account itself.
    assert email.account_has_room(db, user.id, now, known_browser=False)
    # Whatever staff choose, a part is free for it, and new accounts never get the one for orders.
    for total in (2, 3, 7, 20, 100, 399):
        for notices in (0, 50, 300, 399):
            for confirmations in (0, 300, 399):
                settings_store.set_setting(db, "email.daily_total", total)
                settings_store.set_setting(db, "email.daily_notices", notices)
                settings_store.set_setting(db, "email.daily_confirmations", confirmations)
                part = email.parts(db)
                given = part.confirmations + part.orders + part.notices
                assert given + total // 8 <= total, (total, notices, confirmations)
                assert min(part.confirmations, part.orders, part.notices) >= 0
    db.rollback()


def test_a_shops_new_order_comes_before_all_other_news_and_what_did_not_go_is_counted(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    settings_store.set_setting(db, "email.daily_order_news", 5)
    db.commit()
    order = _with_addresses(db, bazaar)
    _used(db, EmailPurpose.ORDER, 3, _user(db, A_PHONE))
    _work()
    assert (len(_mails(email_on, SHOP)), _mails(email_on, BUYER)) == (1, [])
    assert _by_email(db, "order.placed") == [("order.placed", "skipped", "email_part_used")]
    # It stands in MarkX all the same.
    assert "order.placed" in [n["template"] for n in order["buyer"].get("/me/notifications").json()]
    now = datetime.now(UTC)
    said = {f.key: f for f in checks.email_budget(db, now)}["email.order_news"]
    assert (said.severity, said.details) == ("warning", {"sent": 4, "limit": 5})
    # The last place, and then not even a new order.
    _order(bazaar)
    _order(bazaar)
    _work()
    assert len(_mails(email_on, SHOP)) == 2
    said = {f.key: f for f in checks.email_budget(db, datetime.now(UTC))}["email.order_news"]
    assert said.severity == "critical"
    assert "Call the shops" in said.summary
    # An email that only waits its turn is not "half-sent": the mail server has its own alert.
    waiting = db.scalars(
        select(NotificationDelivery).where(NotificationDelivery.channel == "email")
    ).first()
    assert waiting is not None
    waiting.status, waiting.reason = "retrying", "email_deferred"
    waiting.updated_at, waiting.completed_at = now - timedelta(hours=2), None
    db.flush()
    assert checks.stale_notification_deliveries(db, now) == []
    waiting.status = "sending"
    db.flush()
    assert len(checks.stale_notification_deliveries(db, now)) == 1
    db.rollback()

    shown = bazaar.staff.get("/admin/ops/status").json()["news_by_email"]
    assert shown == {"sent": 2, "limit": 5, "no_room": 2, "new_orders": 1, "not_taken": 0}


def test_operations_says_nothing_of_emails_where_none_go_out(bazaar: Bazaar) -> None:
    assert bazaar.staff.get("/admin/ops/status").json()["news_by_email"] is None


def test_a_mail_server_that_takes_nothing_is_tried_again_while_the_news_is_true(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = _with_addresses(db, bazaar)
    email_on.password = "somebody changed it"
    _work()
    assert email_on.taken == []
    waits = {(t, s) for t, s, _ in _by_email(db)}
    assert waits == {("order.placed_for_seller", "retrying"), ("order.placed", "retrying")}
    _as_it_stands(db, order, response_deadline=datetime.now(UTC) - timedelta(minutes=1))
    email_on.password = "abcdefghijklmnop"
    db.execute(
        update(EmailRecord).values(
            created_at=EmailRecord.created_at - timedelta(minutes=20),
            completed_at=EmailRecord.completed_at - timedelta(minutes=20),
        )
    )
    db.commit()
    _work(datetime.now(UTC) + timedelta(minutes=30))
    # The buyer hears it late; to the shop it is of no use any more, and staff see that it
    # never heard of the order.
    assert (_mails(email_on, SHOP), len(_mails(email_on, BUYER))) == ([], 1)
    assert _by_email(db, "order.placed_for_seller")[0][1:] == ("failed", "email_too_late")
    shown = bazaar.staff.get("/admin/ops/status").json()["news_by_email"]
    assert shown == {"sent": 1, "limit": 120, "no_room": 0, "not_taken": 1, "new_orders": 1}


def test_nobody_who_said_that_they_paid_is_told_to_pay(
    db: DbSession, email_on: SmtpStandIn
) -> None:
    bazaar = Bazaar(db)
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911000999")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"], phone="0911555077")
    part = {"seller_order_id": bought.part()["id"], "order_id": bought.order_id}
    now = datetime.now(UTC)

    def true(template: str) -> bool:
        db.rollback()
        return order_email.still_true(db, template, part, now)

    assert true("order.digital_confirmed")
    assert not true("order.digital_paid_for_seller")
    assert _say_paid(bought).status_code == 200
    assert not true("order.digital_confirmed")
    assert true("order.digital_paid_for_seller")
    assert _not_received(bought).status_code == 200
    assert true("order.digital_not_received")
    # Corrected: now the shop has to look once more.
    assert _say_paid(bought, "TESTONLY02").status_code == 200
    assert not true("order.digital_not_received")
    assert not true("order.digital_confirmed")


def test_one_buyer_gets_only_so_many_and_a_shop_all_of_them(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(order_email, "BUYER_A_DAY", 1)
    order = _with_addresses(db, bazaar)
    _work()
    _shop(bazaar, order, "confirm")
    _work()
    assert len(_mails(email_on, BUYER)) == 1
    assert _by_email(db, "order.seller_confirmed") == [
        ("order.seller_confirmed", "skipped", "email_person_daily_limit")
    ]
    # A shop hears of every new order; of one order only so much more.
    monkeypatch.setattr(order_email, "SHOP_AN_ORDER_A_DAY", 1)
    for _ in range(2):
        _order(bazaar)
    _work()
    assert len(_mails(email_on, SHOP)) == 3
    part = {"seller_id": str(bazaar.a_id), "seller_order_id": order["part"]}
    for _ in range(2):
        notify(
            db,
            _user(db, A_PHONE).id,
            "order.talk_for_seller",
            {**part, "order_code": order["code"]},
        )
        db.commit()
        _work()
    assert [r for _, _, r in _by_email(db, "order.talk_for_seller")] == [
        None, "email_person_daily_limit",
    ]  # fmt: skip


def test_after_a_day_nobody_tries_any_more(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_addresses(db, bazaar)
    db.execute(
        update(Notification).values(created_at=Notification.created_at - timedelta(hours=24))
    )
    db.commit()

    def down(*_: Any) -> None:
        raise email.EmailSendError(EmailErrorCode.CONNECTION_FAILED)

    monkeypatch.setattr(email, "send_reserved", down)
    _work()
    assert {(s, r) for _, s, r in _by_email(db)} == {("failed", "email_gave_up")}
    assert not db.scalar(
        select(func.count())
        .select_from(Outbox)
        .where(Outbox.topic == order_email_texts.TOPIC, Outbox.status == "pending")
    )


# -- whoever cannot be reached reads it -----------------------------------------------------------------------


def _news(client: ApiClient) -> dict[str, Any]:
    answer = client.get("/me/news")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_everybody_reads_how_news_reaches_them(
    bazaar: Bazaar, db: DbSession, telegram_linking: Any, email_on: SmtpStandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    both = reach.get_config().model_copy(
        update={
            "telegram_linking_enabled": True,
            "telegram_bot_username": TEST_BOT_USERNAME,
            "telegram_webhook_secret": SecretStr(TEST_WEBHOOK_SECRET),
        }
    )
    monkeypatch.setattr(reach, "get_config", lambda: both)
    # `only_telegram`: an account that opens with Telegram alone (D-183).
    # `phone_offered`: a phone can say yes to news here (D-203).
    nothing = {
        "telegram_refuses": False, "bot_link": None, "only_telegram": False, "phone_offered": True,
    }  # fmt: skip
    shop = bazaar.a
    # Signed in with a number, no address, no Telegram.
    assert _news(shop) == {
        "by": "none", "email_to_do": "add", "can_connect_telegram": True, **nothing,
    }  # fmt: skip
    _set(db, A_PHONE, SHOP, email_confirmed_at=None)
    assert (_news(shop)["by"], _news(shop)["email_to_do"]) == ("none", "confirm")
    _set(db, A_PHONE, SHOP)
    assert _news(shop) == {
        "by": "email", "email_to_do": None, "can_connect_telegram": True, **nothing,
    }  # fmt: skip
    _set(db, A_PHONE, email_confirmed_at=None, telegram_id=501)
    assert _news(shop) == {
        "by": "telegram", "email_to_do": "confirm", "can_connect_telegram": False, **nothing,
    }  # fmt: skip
    # Telegram refuses, and there is no address: they read it, with the way to the bot.
    _set(db, A_PHONE, telegram_refused_at=func.now())
    said = _news(shop)
    assert (said["by"], said["telegram_refuses"]) == ("none", True)
    assert said["bot_link"].startswith("https://t.me/")
    # No news by email at all: nothing to do about the address.
    settings_store.set_setting(db, "email.daily_order_news", 0)
    db.commit()
    assert _news(shop)["email_to_do"] is None
    assert ApiClient().get("/me/news").status_code == 401


@pytest.mark.usefixtures("telegram_linking")
def test_whoever_writes_to_the_bot_again_is_told_there_again(bazaar: Bazaar, db: DbSession) -> None:
    _set(db, A_PHONE, telegram_id=501, telegram_refused_at=func.now())
    _set(db, _buyers_phone(_order(bazaar)), telegram_id=502, telegram_refused_at=func.now())
    assert _webhook(_message("/start", 501)).status_code == 200
    assert _user(db, A_PHONE).telegram_refused_at is None
    assert db.scalar(select(func.count(User.telegram_refused_at))) == 1
    # So is whoever got a message there.
    _set(db, A_PHONE, telegram_refused_at=func.now())
    _work()
    assert _user(db, A_PHONE).telegram_refused_at is None
    assert db.scalar(select(func.count(SellerOrder.id))) == 1
