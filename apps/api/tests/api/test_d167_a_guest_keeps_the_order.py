"""D-167: a buyer without an account keeps the order, in Telegram or by email, hears there what
becomes of it, and finds it again. Every test here fails on the code before D-167."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session, User
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.kept import news as kept_news
from markx.kept import service as kept
from markx.kept import texts as kept_texts
from markx.notifications import email, texts
from markx.notifications.models import EmailRecord, Notification, Outbox
from markx.notifications.push import PushErrorCode, PushStatus, read_dev_push_outbox
from markx.ops import retention
from markx.orders import service
from markx.orders.models import KeptOrder, KeptOrderNews, Order, SellerOrder
from markx.telegram_bot import kept as bot
from tests.api.test_d108_guest_checkout import _guest_order, _split, _stored, _track
from tests.api.test_d166_news_reach_whoever_has_no_telegram import _set, _telegram_says, _work
from tests.api.test_telegram_linking import _message, _update_ids, _webhook
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.standins.smtp import SmtpStandIn

TG = 700_100_201
GUEST = "guest@example.com"
NO, PERHAPS = PushStatus.FAILED, PushStatus.UNKNOWN


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    _work()
    return made


class Kept:
    """A guest's order, and what a guest does with it."""

    def __init__(self, bazaar: Bazaar, db: DbSession, n: int = 0, **more: Any) -> None:
        self.bazaar, self.db = bazaar, db
        self.guest, self.placed = _guest_order(
            bazaar, phone=f"09117760{n:02d}", ip=f"203.0.113.{20 + n}", **more
        )
        self.code = str(self.placed["order_code"])
        self.order = _stored(db, self.code)
        self.part = str(
            db.scalar(select(SellerOrder.id).where(SellerOrder.order_id == self.order.id))
        )
        self.route, self.link = _split(self.placed["tracking_path"])

    def state(self) -> dict[str, Any]:
        answer = ApiClient().get(f"{self.route}/keep", params=self.link)
        assert answer.status_code == 200, answer.text
        return dict(answer.json())

    def by_email(
        self, address: str = GUEST, language: str = "en", ip: str = "198.51.100.61"
    ) -> Any:
        return ApiClient(ip=ip).post(
            f"{self.route}/keep/email", params=self.link,
            json={"email": address, "language": language},
        )  # fmt: skip

    def start(self, telegram_id: int = TG) -> dict[str, Any]:
        payload = parse_qs(urlsplit(self.state()["telegram_link"]).query)["start"][0]
        assert re.fullmatch("[A-Za-z0-9_-]{1,64}", payload)
        return _said(_message(f"/start {payload}", telegram_id))

    def shop(self, *steps: str) -> None:
        base = f"/seller/{self.bazaar.a_id}/orders/{self.part}"
        for step in steps:
            body = (
                {"reason": "Demo reason"}
                if step in ("decline", "delivery-failed", "return")
                else {}
            )
            answer = self.bazaar.a.post(f"{base}/{step}", json=body)
            assert answer.status_code == 200, (step, answer.text)


def _said(update_: dict[str, Any]) -> dict[str, Any]:
    answer = _webhook(update_)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _press(data: str, telegram_id: int = TG, update_id: int | None = None) -> dict[str, Any]:
    person = {"id": telegram_id, "is_bot": False, "first_name": "Abebe", "language_code": "en"}
    return _said(
        {
            "update_id": update_id or next(_update_ids),
            "callback_query": {
                "id": "1", "from": person, "data": data,
                "message": {"message_id": 7, "chat": {"id": telegram_id, "type": "private"}},
            },
        }
    )  # fmt: skip


def _buttons(answer: dict[str, Any]) -> dict[str, str]:
    rows = answer.get("reply_markup", {}).get("inline_keyboard", [])
    return {b["text"]: b.get("url") or b["callback_data"] for row in rows for b in row}


def _news(db: DbSession) -> list[tuple[str, str, str | None]]:
    db.rollback()
    return [
        (n.template, n.status, n.reason)
        for n in db.scalars(select(KeptOrderNews).order_by(KeptOrderNews.created_at, KeptOrderNews.id))
    ]  # fmt: skip


def _mails(standin: SmtpStandIn, to: str = GUEST) -> list[Any]:
    return [one for one in standin.taken if one.recipient == to]


def _links(mail: Any) -> dict[str, str]:
    html = mail.part("html")
    return {
        re.sub("<[^>]+>", "", label): href.replace("&amp;", "&")
        for href, label in re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', html)
    }


def _end(token_link: str, **more: Any) -> Any:
    return ApiClient().post(
        "/guest-orders/emails", json={"token": token_link.partition("#")[2], **more}
    )


# -- in my Telegram --------------------------------------------------------------------------------


def test_start_keeps_the_order_in_this_telegram_and_makes_no_account(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = Kept(bazaar, db)
    people = db.scalar(select(func.count(User.id)))
    sessions = db.scalar(select(func.count(Session.id)))
    said = order.start()
    assert order.code in said["text"]
    assert "phone" not in said["text"].lower()
    # The order's own link, which ends when the first one did.
    opens = _buttons(said)[f"Open order {order.code}"]
    where = urlsplit(opens)
    assert where.path == f"/en/track/{order.order.id}"
    ends = int(parse_qs(where.query)["expires"][0])
    assert ends == int(order.order.created_at.timestamp()) + service.TRACKING_LINK_SECONDS
    page = _track(f"/api/v1/track/{order.order.id}?{where.query}")
    assert page["code"] == order.code
    assert order.state()["in_telegram"]
    # Nobody has an account by that, and nobody is signed in.
    db.rollback()
    assert db.scalar(select(func.count(User.id))) == people
    assert db.scalar(select(func.count(Session.id))) == sessions
    # Pressed again it is the same order, kept once.
    order.start()
    assert db.scalar(select(func.count(KeptOrder.id))) == 1


def test_what_becomes_of_it_comes_there_until_it_has_ended(bazaar: Bazaar, db: DbSession) -> None:
    order = Kept(bazaar, db)
    order.start()
    order.shop("confirm", "ready", "dispatch")
    _work()  # only the last of them is still true
    order.shop("delivery-failed")
    _work()
    sent = [m for m in read_dev_push_outbox() if m["telegram_id"] == TG]
    assert [m["template"] for m in sent] == ["order.out_for_delivery", "order.delivery_failed"]
    for one in sent:
        assert one["params"] == {"order_code": order.code}
        said = texts.render_telegram(one["template"], one["params"], one["language"])
        assert order.code in said
        assert list(_buttons({"reply_markup": one["reply_markup"]})) == [
            f"Open order {order.code}", "Tell me nothing more of it", "My orders without an account",
        ]  # fmt: skip
    # The account that has the number typed for the delivery hears nothing.
    db.rollback()
    owner = _stored(db, order.code)
    assert owner.buyer_user_id is None
    assert not db.scalar(
        select(func.count(Notification.id)).where(Notification.template == "order.delivery_failed")
    )


def test_one_press_stops_it_and_another_begins_again(bazaar: Bazaar, db: DbSession) -> None:
    order = Kept(bazaar, db)
    said = order.start()
    stop = _buttons(said)["Tell me nothing more of it"]
    # Nobody else's Telegram can stop it.
    assert "No order" in _press(stop, TG + 1)["text"] or "no order" in _press(stop, TG + 1)["text"]
    first_press = next(_update_ids)
    stopped = _press(stop, update_id=first_press)
    assert "nothing more" in stopped["text"]
    order.shop("confirm")
    _work()
    assert [m for m in read_dev_push_outbox() if m["telegram_id"] == TG] == []
    # The link works on, and one press brings the news back.
    assert f"Open order {order.code}" in _buttons(stopped)
    _press(_buttons(stopped)["Tell me again"])
    # Telegram delivers the first press once more: it is answered with how it stands.
    again = _press(stop, update_id=first_press)
    assert "nothing more" not in again["text"]
    order.shop("ready", "dispatch")
    _work()
    assert len([m for m in read_dev_push_outbox() if m["telegram_id"] == TG]) == 1


def test_one_press_shows_every_order_kept_in_this_telegram(bazaar: Bazaar, db: DbSession) -> None:
    first, second = Kept(bazaar, db), Kept(bazaar, db, 1)
    first.start()
    second.start()
    Kept(bazaar, db, 2).start(TG + 5)
    for answer in (_press("kept"), _said(_message("/start kept", TG))):
        assert list(_buttons(answer)) == [f"Open order {second.code}", f"Open order {first.code}"]
    # Whoever only opens the bot finds the button; a stranger's list is empty.
    hello = _said(_message("/start", TG + 9))
    assert "kept" in _buttons(hello).values()
    assert "no order without an account" in _press("kept", TG + 9)["text"]
    # Once the link has ended there is nothing to open.
    db.execute(
        update(Order).where(Order.id == first.order.id).values(created_at=func.now() - timedelta(days=61))
    )  # fmt: skip
    db.commit()
    assert list(_buttons(_press("kept"))) == [f"Open order {second.code}"]


def test_a_markx_account_with_the_same_telegram_stays_apart(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer("0911555066")
    _set(db, "0911555066", telegram_id=TG)
    order = Kept(bazaar, db)
    said = order.start()
    account = _set(db, "0911555066")
    for hidden in (str(account.id), "0911555066", "251911555066"):
        assert hidden not in str(said)
    assert buyer.get("/me/orders").json() == []
    assert order.code not in buyer.get("/me/notifications").text
    order.shop("confirm")
    _work()
    # Once, for the kept order; the account was told nothing.
    assert len([m for m in read_dev_push_outbox() if m["telegram_id"] == TG]) == 1
    assert buyer.get("/me/notifications").json() == []
    # The bot's own answer has one more button behind those of every buyer (D-200), and nothing of the
    # order.
    helped = _said(_message("/help", TG))
    assert order.code not in str(helped)
    *ways, last = _buttons(helped).values()
    assert last == "kept"
    assert [way.rsplit("/", 1)[-1] for way in ways] == ["orders", "en", "help"]


def test_a_token_that_is_wrong_old_or_of_an_account_keeps_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = Kept(bazaar, db)
    good = kept.telegram_token(order.order, datetime.now(UTC))
    old = kept.telegram_token(order.order, datetime.now(UTC) - timedelta(hours=2))
    changed = good[:10] + ("A" if good[10] != "A" else "B") + good[11:]
    for bad in (old, changed):
        assert "does not work any more" in _said(_message(f"/start {bad}", TG))["text"] or (
            "አይሠራም" in _said(_message(f"/start {bad}", TG))["text"]
        )
    assert db.scalar(select(func.count(KeptOrder.id))) == 0
    # A signed-in buyer's order has its account, and is kept nowhere else.
    from tests.api.test_d165_i_see_every_order import _order

    mine = _order(bazaar)
    row = _stored(db, mine["code"])
    assert kept.keep_in_telegram(db, kept.telegram_token(row, datetime.now(UTC)), TG) is None
    route, link = _split(service.issue_tracking_link(row).path)
    assert ApiClient().get(f"{route}/keep", params=link).status_code == 404
    forged = {**order.link, "signature": "A" * 43}
    assert ApiClient().get(f"{order.route}/keep", params=forged).status_code == 404


def test_an_answer_that_telegram_lost_comes_again_and_changes_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = Kept(bazaar, db)
    payload = kept.telegram_token(order.order, datetime.now(UTC))
    asked = _message(f"/start {payload}", TG)
    first = _said(asked)
    _press(_buttons(first)["Tell me nothing more of it"])
    again = _said(asked)
    assert again["text"] == first["text"]
    db.rollback()
    assert db.scalar(select(KeptOrder.stopped_at)) is not None


# -- by email --------------------------------------------------------------------------------------------


def test_the_link_comes_by_email_and_then_what_becomes_of_the_order(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    assert order.state() | {"telegram_link": "", "phone_key": ""} == {
        "open": True, "telegram_link": "", "in_telegram": False, "email_offered": True,
        "email_to": None, "email_can_change": False, "new_codes": 0, "telegram_by_email": False,
        "addresses_left": 3, "phone_key": "", "on_a_phone": False, "on_this_phone": False,
    }  # fmt: skip
    answer = order.by_email()
    assert answer.status_code == 200, answer.text
    assert answer.json()["email_to"] == "g•••t@example.com"
    order.by_email()  # a second press sends nothing
    _work()
    order.shop("confirm", "ready")
    order.shop("dispatch")
    _work()
    subjects = [str(m.message["Subject"]) for m in _mails(email_on)]
    assert subjects == [
        f"{BRAND}: Your order {order.code}: keep this email",
        f"{BRAND}: Order {order.code} is on the way",
    ]
    door = _track(order.placed["tracking_path"])["seller_orders"][0]["handover_code"]
    assert door
    address = _stored(db, order.code).address_snapshot
    for mail in _mails(email_on):
        links = _links(mail)
        page = urlsplit(links["Open the order"])
        assert page.path == f"/en/track/{order.order.id}"
        assert _track(f"/api/v1/track/{order.order.id}?{page.query}")["code"] == order.code
        assert f"No more emails about order {order.code}" in links
        assert f"This is not mine: I did not order {order.code}" in links
        said = f"{mail.message['Subject']}{mail.part('plain')}{mail.part('html')}"
        private = [door, "0911776", "+251", GUEST]
        private += [
            str(address[k])
            for k in ("recipient_name", "landmark", "area_name_en")
            if address.get(k)
        ]
        for one in private:
            assert one not in said, one


def test_the_address_is_corrected_and_the_first_one_gets_nothing_more(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    order.by_email("wrong@example.com")
    assert order.state()["email_can_change"]
    changed = order.by_email()
    assert (changed.status_code, changed.json()["email_can_change"]) == (200, True)
    _work()
    order.shop("confirm")
    _work()
    # What still waited for the first address was never sent.
    assert _mails(email_on, "wrong@example.com") == []
    assert [str(m.message["Subject"]) for m in _mails(email_on)] == [
        f"{BRAND}: Your order {order.code}: keep this email",
        f"{BRAND}: The shop accepted order {order.code}",
    ]
    db.rollback()
    assert db.scalar(select(func.count(KeptOrder.id))) == 1
    # Three different addresses in all (D-190; until then two), and never a fourth.
    third = order.by_email("third@example.com")
    assert (third.status_code, third.json()["email_can_change"]) == (200, False)
    fourth = order.by_email("fourth@example.com")
    assert (fourth.status_code, error_code(fourth)) == (409, "kept_email_corrected")


def test_one_press_in_an_email_ends_it(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    order.by_email()
    _work()
    links = _links(_mails(email_on)[0])
    stop = links[f"No more emails about order {order.code}"]
    assert urlsplit(stop).path == "/en/order-emails"
    assert _end(stop).json() == {"emails": False, "can_undo": True}
    assert _end(stop).json() == {"emails": False, "can_undo": True}
    order.shop("confirm")
    _work()
    assert len(_mails(email_on)) == 1
    # Taken back, and the news come again.
    assert _end(stop, again=True).json() == {"emails": True, "can_undo": True}
    order.shop("ready", "dispatch")
    _work()
    assert len(_mails(email_on)) == 2
    wrong = stop[:-1] + ("0" if stop[-1] != "0" else "1")
    assert (_end(wrong).status_code, error_code(_end(wrong))) == (404, "kept_link_invalid")


def test_this_is_not_mine_ends_it_for_every_order_of_that_address(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    order.by_email()
    _work()
    not_mine = _links(_mails(email_on)[0])[f"This is not mine: I did not order {order.code}"]
    assert _end(not_mine).json() == {"emails": False, "can_undo": False}
    assert _end(not_mine, again=True).json() == {"emails": False, "can_undo": False}
    order.shop("confirm")
    # Whoever types this address for another order gets the same answer, and no email goes there.
    another = Kept(bazaar, db, 1)
    said = another.by_email()
    assert (said.status_code, said.json()["email_to"]) == (200, "g•••t@example.com")
    another.shop("confirm")
    _work()
    assert len(_mails(email_on)) == 1
    # The buyer of the first order may still correct the address; the word of the other stands.
    assert order.by_email("right@example.com").status_code == 200
    Kept(bazaar, db, 2).by_email()
    _work()
    assert (len(_mails(email_on, "right@example.com")), len(_mails(email_on))) == (1, 1)
    # Until a while has passed.
    with session_scope() as session:
        retention.prune(session, now=datetime.now(UTC) + timedelta(days=31))
    assert Kept(bazaar, db, 3).by_email(ip="198.51.100.62").status_code == 200
    _work()
    assert len(_mails(email_on)) == 2


def test_one_inbox_has_one_word_and_one_count_however_it_is_written(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = Kept(bazaar, db)
    order.by_email("a.guest@gmail.com")
    _work()
    first = _links(_mails(email_on, "a.guest@gmail.com")[0])
    _end(first[f"This is not mine: I did not order {order.code}"])
    assert order.by_email("aguest+orders@gmail.com").status_code == 200
    Kept(bazaar, db, 1).by_email("aguest@googlemail.com")
    _work()
    assert len(email_on.taken) == 1
    # And one inbox has one count of emails a day.
    monkeypatch.setattr(kept, "EMAILS_PER_ADDRESS_PER_DAY", 1)
    for n, name in enumerate(("many@example.com", "many+2@example.com"), 2):
        Kept(bazaar, db, n).by_email(name)
    _work()
    assert len(email_on.taken) == 2


def test_what_guests_ask_for_takes_nothing_from_a_forgotten_password(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    here = "198.51.100.55"
    # What one address may ask for stands higher since D-208; here it is what it was.
    settings_store.set_setting(db, "auth.email_requests_per_ip_per_hour", 20)
    db.commit()
    said = [_lost(f"guest{n}@example.com", ip=here).status_code for n in range(21)]
    assert (said[0], said[-1]) == (202, 429)
    forgot = ApiClient(ip=here).post(
        "/auth/email/forgot",
        json={"email": "somebody@example.com", "language": "en", "bot_token": "solved"},
    )
    assert forgot.status_code in (200, 202), forgot.text


@pytest.mark.parametrize("how", ["corrected", "not_mine", "stopped"])
def test_what_is_said_while_an_email_is_written_still_counts(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    order = Kept(bazaar, db)
    order.by_email("wrong@example.com")
    _work()
    link = _links(_mails(email_on, "wrong@example.com")[0])
    order.shop("confirm")
    real = kept_news._message

    def meanwhile(*args: Any) -> Any:
        written = real(*args)
        monkeypatch.setattr(kept_news, "_message", real)
        if how == "corrected":
            assert order.by_email().status_code == 200
        else:
            label = (
                "This is not mine: I did not order"
                if how == "not_mine"
                else "No more emails about order"
            )
            assert _end(link[f"{label} {order.code}"]).status_code == 200
        return written

    monkeypatch.setattr(kept_news, "_message", meanwhile)
    _work()
    assert len(_mails(email_on, "wrong@example.com")) == 1
    assert ("order.seller_confirmed", "skipped", "stopped") in _news(db)
    # The corrected address gets the link, and nothing that was said before.
    assert len(_mails(email_on)) == (1 if how == "corrected" else 0)


def test_a_worker_that_was_away_for_days_ends_what_it_finds(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = Kept(bazaar, db)
    order.start()
    order.shop("confirm")
    with session_scope() as session:
        session.execute(
            update(KeptOrderNews).values(created_at=datetime.now(UTC) - timedelta(days=2))
        )
    _telegram_says(monkeypatch, (PushErrorCode.RATE_LIMITED, NO))
    monkeypatch.setattr("markx.kept.news.get_push_sender", _sender_of(monkeypatch))
    _work()
    assert _news(db) == [("order.seller_confirmed", "failed", PushErrorCode.RATE_LIMITED.value)]


def test_there_are_limits_for_one_address_one_browser_and_one_network(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept, "EMAILS_PER_ADDRESS_PER_DAY", 2)
    order = Kept(bazaar, db)
    order.by_email()
    _work()
    order.shop("confirm")
    _work()
    order.shop("ready", "dispatch")
    _work()
    assert len(_mails(email_on)) == 2
    assert _news(db)[-1] == ("order.out_for_delivery", "skipped", "email_address_daily_limit")
    # One browser: its own count, whatever network it comes from.
    monkeypatch.setattr(kept, "ADDRESSES_PER_BROWSER_PER_DAY", 1)
    refused = order.by_email("other@example.com", ip="198.51.100.77")
    assert (refused.status_code, error_code(refused)) == (429, "email_requests_paused")
    # One inbox: from several networks, the count of "Forgot password?".
    codes = []
    for n in range(1, 9):
        said = Kept(bazaar, db, n).by_email("many@example.com", ip=f"198.51.{n}.1")
        codes.append(said.status_code)
    assert codes[0] == 200
    assert codes[-1] == 429


def test_kept_in_both_it_comes_in_telegram_and_by_email_only_when_telegram_says_no(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = Kept(bazaar, db)
    order.start()
    order.by_email()
    _work()
    order.shop("confirm")
    _work()
    assert len(_mails(email_on)) == 1  # the link
    assert len([m for m in read_dev_push_outbox() if m["telegram_id"] == TG]) == 1
    asked = _telegram_says(
        monkeypatch, (PushErrorCode.TIMEOUT, PERHAPS), (PushErrorCode.RECIPIENT_BLOCKED, NO)
    )
    monkeypatch.setattr("markx.kept.news.get_push_sender", _sender_of(monkeypatch))
    order.shop("ready", "dispatch")
    _work()
    # Nobody knows whether Telegram took it: no email repeats it.
    assert (len(asked), len(_mails(email_on))) == (1, 1)
    order.shop("delivery-failed")
    _work()
    assert (len(asked), len(_mails(email_on))) == (2, 2)
    assert _news(db)[-1][:2] == ("order.delivery_failed", "accepted")


def test_nothing_more_in_telegram_is_nothing_more_by_email_too(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    """D-168: where an order is kept in both, the button under a message in Telegram ended the
    news there, and they came by email from then on."""
    order = Kept(bazaar, db)
    order.by_email()
    said = order.start()
    _work()
    stopped = _press(_buttons(said)["Tell me nothing more of it"])
    order.shop("confirm")
    _work()
    assert _news(db) == [("kept.link", "accepted", None)]
    assert len(_mails(email_on)) == 1
    # "Tell me again" brings back both, and still one message.
    _press(_buttons(stopped)["Tell me again"])
    state = order.state()
    assert (state["in_telegram"], state["email_to"]) == (True, "g•••t@example.com")
    order.shop("ready", "dispatch")
    _work()
    assert len(_mails(email_on)) == 1
    assert _news(db)[-1] == ("order.out_for_delivery", "accepted", None)
    # What was ended in the email itself stays ended.
    links = _links(_mails(email_on)[0])
    _end(links[f"No more emails about order {order.code}"])
    _press(_buttons(said)["Tell me nothing more of it"])
    _press(_buttons(stopped)["Tell me again"])
    assert (order.state()["in_telegram"], order.state()["email_to"]) == (True, None)


@pytest.mark.parametrize(
    "word", ["No more emails about order", "This is not mine: I did not order"]
)
def test_what_was_ended_in_the_email_after_telegram_stays_ended(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, word: str
) -> None:
    order = Kept(bazaar, db)
    order.by_email()
    said = order.start()
    _work()
    link = _links(_mails(email_on)[0])[f"{word} {order.code}"]
    stopped = _press(_buttons(said)["Tell me nothing more of it"])
    ended = _end(link).json()
    _press(_buttons(stopped)["Tell me again"])
    assert (order.state()["in_telegram"], order.state()["email_to"]) == (True, None)
    assert _end(link).json() == ended
    order.shop("confirm")
    _work()
    assert len(_mails(email_on)) == 1


def test_goods_that_went_back_are_found_while_markx_still_asks(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    order.by_email()
    _work()
    order.shop("confirm", "ready", "dispatch", "delivery-failed", "return")
    _work()
    before = len(_mails(email_on))
    assert order.state()["open"]  # "Did you get this order?" can still be answered
    _lost(GUEST)
    _work()
    assert len(_mails(email_on)) == before + 1
    assert not kept.is_open(db, order.order, datetime.now(UTC) + timedelta(days=8))


def _sender_of(monkeypatch: pytest.MonkeyPatch) -> Any:
    from markx.worker import outbox

    return outbox.get_push_sender


def test_a_worker_that_stops_in_the_middle_sends_nothing_twice(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Crash(BaseException):
        pass

    order = Kept(bazaar, db)
    order.by_email()
    real = email.send_reserved

    def dies(*args: Any) -> None:
        real(*args)
        raise Crash

    monkeypatch.setattr(email, "send_reserved", dies)
    with pytest.raises(Crash):
        _work()
    monkeypatch.setattr(email, "send_reserved", real)
    _work(datetime.now(UTC) + timedelta(minutes=5))
    assert len(_mails(email_on)) == 1
    assert _news(db) == [("kept.link", "unknown", "interrupted")]


# -- "I lost my order" -------------------------------------------------------------------------------------


def _lost(address: str, ip: str = "198.51.100.99", **more: Any) -> Any:
    body = {"email": address, "language": "en", "bot_token": "solved", **more}
    return ApiClient(ip=ip).post("/guest-orders/lost", json=body)


def test_the_links_of_the_open_orders_go_to_their_address_once_more(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    first, second, over = (Kept(bazaar, db, n) for n in range(3))
    for order in (first, second, over):
        order.by_email()
    Kept(bazaar, db, 3).by_email("somebody@example.com")
    _work()
    over.shop("decline")
    _work()
    before = len(_mails(email_on))
    known, unknown = _lost(GUEST), _lost("nobody@example.com")
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    _work()
    assert len(_mails(email_on)) == before + 1
    assert _mails(email_on, "nobody@example.com") == []
    links = _links(_mails(email_on)[-1])
    opened = [label for label in links if label.startswith("Open order")]
    assert opened == [f"Open order {second.code}", f"Open order {first.code}"]
    page = urlsplit(links[opened[0]])
    assert _track(f"/api/v1/track/{second.order.id}?{page.query}")["code"] == second.code
    assert f"This is not mine: I did not order {first.code}" in links
    # What waits for the worker names no address.
    waited = db.scalars(select(Outbox.payload).where(Outbox.topic == kept.TOPIC_LOST)).all()
    assert GUEST not in str(waited)
    assert "nobody" not in str(waited)


def test_a_lost_order_has_the_limits_of_a_forgotten_password(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    refused = _lost(GUEST, bot_token="bot")
    assert (refused.status_code, error_code(refused)) == (403, "bot_check_failed")
    answers = [_lost("nobody@example.com").status_code for _ in range(6)]
    assert answers[0] == 202
    assert answers[-1] == 429
    # They are counted apart from the links of an account with that address.
    forgot = ApiClient(ip="198.51.100.98").post(
        "/auth/email/forgot",
        json={"email": "nobody@example.com", "language": "en", "bot_token": "solved"},
    )
    assert forgot.status_code in (200, 202), forgot.text


def test_without_email_or_a_bot_nothing_of_it_is_offered(db: DbSession) -> None:
    bazaar = Bazaar(db)
    # Nor on the phone, where that is switched off (D-203).
    settings_store.set_setting(db, "phone.enabled", False)
    db.commit()
    order = Kept(bazaar, db)
    assert order.state() == {
        "open": True, "telegram_link": None, "in_telegram": False, "email_offered": False,
        "email_to": None, "email_can_change": False, "new_codes": 0, "telegram_by_email": False,
        "addresses_left": 0, "phone_key": None, "on_a_phone": False, "on_this_phone": False,
    }  # fmt: skip
    assert error_code(order.by_email()) == "email_sending_off"
    assert error_code(_lost(GUEST)) == "email_sending_off"
    assert ApiClient().get("/guest-orders/lost").json() == {"telegram_link": None, "email": False}


def test_without_a_part_of_the_days_emails_the_way_by_email_is_not_offered(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    order.by_email()
    with session_scope() as session:
        settings_store.set_setting(session, "email.daily_order_news", 0)
    # Nor does the page say that news go to an address, or offer to correct it.
    state = order.state()
    assert (state["email_offered"], state["email_to"], state["email_can_change"]) == (
        False, None, False,
    )  # fmt: skip
    assert error_code(order.by_email()) == "email_sending_off"
    assert ApiClient().get("/guest-orders/lost").json()["email"] is False


# -- what stays, and what goes --------------------------------------------------------------------------------


def test_the_shop_and_staff_see_nothing_of_where_it_is_kept(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    base = f"/seller/{bazaar.a_id}/orders/{order.part}"
    order.shop("confirm")
    before = bazaar.a.get(base).json()
    order.start()
    order.by_email()
    assert bazaar.a.get(base).json() == before
    assert str(TG) not in bazaar.staff.get("/admin/orders", params={"show": "all"}).text


def test_the_telegram_number_and_the_address_go_thirty_days_after_the_order_ended(
    bazaar: Bazaar, db: DbSession, migrator_engine: Any, email_on: SmtpStandIn
) -> None:
    ended, going, never = (Kept(bazaar, db, n) for n in range(3))
    for order in (ended, going, never):
        order.start()
        order.by_email(f"{order.code.lower()}@example.com")
    ended.shop("decline")
    now = datetime.now(UTC)

    def kept_now() -> set[str]:
        db.rollback()
        return set(
            db.scalars(
                select(Order.code)
                .join(KeptOrder, KeptOrder.order_id == Order.id)
                .where(KeptOrder.telegram_id.is_not(None) | KeptOrder.email.is_not(None))
            )
        )

    for days, left in ((29, {ended.code, going.code, never.code}), (31, {going.code, never.code})):
        with session_scope() as session:
            retention.prune(session, now=now + timedelta(days=days))
        assert kept_now() == left, days
    with migrator_engine.connect() as owner:
        rows = owner.execute(text("select * from kept_orders where forgotten_at is not null")).all()
    assert len(rows) == 2
    assert str(TG) not in str(rows)
    assert ended.code.lower() not in str(rows)
    # Nothing begins again for an order that was forgotten; and one that never ended is forgotten
    # once its link has been over for as long.
    assert "Open order" in str(_buttons(_press("kept")))
    with session_scope() as session:
        retention.prune(session, now=now + timedelta(days=91))
    assert kept_now() == set()


def test_the_role_for_analysis_reads_neither(db: DbSession) -> None:
    def reads(table: str, column: str) -> bool:
        asked = "select has_column_privilege('markx_readonly', :table, :column, 'select')"
        return bool(db.scalar(text(asked), {"table": table, "column": column}))

    assert reads("kept_orders", "channel")
    hidden = [("kept_orders", c) for c in ("telegram_id", "email", "email_ref")]
    hidden.append(("order_email_refusals", "email_ref"))
    assert [one for one in hidden if reads(*one)] == []


# -- the words -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "am"])
def test_every_message_exists_in_both_languages(language: str) -> None:
    common = {
        "to": GUEST, "language": language, "link": "https://markx.example/x",
        "stop": "https://markx.example/s", "not_mine": "https://markx.example/n", "contact": "",
        "origin": "https://markx.example",
    }  # fmt: skip
    made = [kept_texts.link_email(code="MX-7K3F9Q", **common)]
    made += [
        kept_texts.news_email(
            template=template,
            params={"order_code": "MX-7K3F9Q", "arrives_on": "2027-01-20"},
            **common,
        )
        for template in sorted(kept_texts.TEMPLATES)
    ]
    made.append(
        kept_texts.lost_email(
            to=GUEST, language=language, contact="", origin="https://markx.example",
            orders=[("MX-7K3F9Q", "https://markx.example/x", "https://markx.example/n")],
        )
    )  # fmt: skip
    for one in made:
        said = one.subject + one.text
        assert "MX-7K3F9Q" in said
        assert "{" not in said
        assert bool(re.search("[\u1200-\u137f]", said)) == (language == "am")
        assert f'<html lang="{language}">' in one.html
    assert bot.language_of({"language_code": "en-GB"}) == "en"
    assert bot.language_of({"language_code": "am"}) == bot.language_of({}) == "am"


def test_an_email_to_a_guest_belongs_to_nobodys_account(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    order.by_email()
    _work()
    record = db.scalars(select(EmailRecord)).one()
    assert (record.purpose, record.user_id, record.status) == ("order", None, "accepted")
    shown = bazaar.staff.get("/admin/ops/status").json()["news_by_email"]
    assert shown["sent"] == 1
    assert get_config().public_origin
    assert isinstance(order.order.id, uuid.UUID)
