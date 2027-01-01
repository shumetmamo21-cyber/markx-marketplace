"""D-203: news on the phone itself, for whoever says yes there. Every test here fails on the code
before D-203."""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session
from markx.backup import escrow
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.config import Config, get_config
from markx.notifications import delivery, order_email_texts, service, texts
from markx.notifications.models import NotificationDelivery, Outbox, Phone
from markx.notifications.push import PushErrorCode, PushStatus, read_dev_push_outbox
from markx.orders.models import KeptOrder, KeptOrderNews, Order
from markx.orders.service import issue_tracking_link
from markx.phones import crypto, news, sender
from markx.phones import service as phones
from markx.phones.sender import PhoneErrorCode, PhoneSendError, read_dev_phone_outbox
from markx.sellers.models import SellerMember
from markx.worker import outbox as push_sender
from markx.worker.outbox import drain
from tests.api.test_d165_i_see_every_order import _order, _shop
from tests.api.test_d166_news_reach_whoever_has_no_telegram import (
    BUYER,
    PRIVATE,
    SHOP,
    _buyers_phone,
    _mails,
    _set,
    _telegram_says,
    _user,
    _with_addresses,
    _work,
)
from tests.api.test_d167_a_guest_keeps_the_order import Kept
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import join_team
from tests.standins.smtp import SmtpStandIn

NO, PERHAPS = PushStatus.FAILED, PushStatus.UNKNOWN


class Browser:
    """A browser that said yes, with the half of its keys that it keeps to itself."""

    def __init__(self, n: int, host: str = "fcm.googleapis.com") -> None:
        self.key = ec.generate_private_key(crypto.CURVE)
        self.secret = bytes([n]) * 16
        self.endpoint = f"https://{host}/fcm/send/browser-{n}"
        self.given = {
            "endpoint": self.endpoint,
            "point": crypto.b64(crypto.public_point(self.key)),
            "secret": crypto.b64(self.secret),
        }

    def yes(self, language: str = "en") -> dict[str, str]:
        return {**self.given, "language": language}

    def reads(self, body: bytes) -> dict[str, str]:
        """What the browser makes of a message, by the standard and not by MarkX's code."""
        salt, size, length = body[:16], int.from_bytes(body[16:20]), body[20]
        ours, said = body[21 : 21 + length], body[21 + length :]
        assert size >= len(body)
        shared = self.key.exchange(
            ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(crypto.CURVE, ours)
        )
        point = crypto.public_point(self.key)
        material = crypto._hkdf(self.secret, shared, b"WebPush: info\0" + point + ours, 32)
        key = crypto._hkdf(salt, material, b"Content-Encoding: aes128gcm\0", 16)
        nonce = crypto._hkdf(salt, material, b"Content-Encoding: nonce\0", 12)
        plain = AESGCM(key).decrypt(nonce, said, None)
        assert plain.endswith(b"\x02")
        return dict(json.loads(plain[:-1]))


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    _work()
    return made


@pytest.fixture(autouse=True)
def _nobody_is_left_alone() -> None:
    sender._silent.clear()


def _yes(client: ApiClient, browser: Browser, language: str = "en") -> dict[str, Any]:
    answer = client.post("/phone/yes", json=browser.yes(language))
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _shown(browser: Browser | None = None) -> list[dict[str, Any]]:
    return [
        one
        for one in read_dev_phone_outbox()
        if browser is None or one["endpoint"] == browser.endpoint
    ]


def _titles(browser: Browser | None = None) -> list[str]:
    return [one["title"] for one in _shown(browser)]


def _in_telegram(telegram_id: int) -> list[str]:
    """The news of orders that went there."""
    return [
        m["template"]
        for m in read_dev_push_outbox()
        if m["telegram_id"] == telegram_id and m["template"].startswith("order.")
    ]


def _ways(db: DbSession, template: str) -> dict[str, tuple[str, str | None]]:
    db.rollback()
    return {
        row.channel: (row.status, row.reason)
        for row in db.scalars(
            select(NotificationDelivery).where(NotificationDelivery.template == template)
        )
        if row.channel != "sms"
    }


def _phones_say(monkeypatch: pytest.MonkeyPatch, *answers: PhoneErrorCode | None) -> list[str]:
    """What the phones' services answer, one after the other; the last one stays."""
    asked: list[str] = []

    class Answers:
        provider = "stand-in"

        def send(self, to: sender.Address, message: sender.Message) -> None:
            code = answers[min(len(asked), len(answers) - 1)]
            asked.append(message.tag)
            if code is not None:
                raise PhoneSendError(code)

    for where in ("markx.phones.sender", "markx.kept.news"):
        monkeypatch.setattr(f"{where}.get_phone_sender", lambda: Answers())
    return asked


# -- the standard ----------------------------------------------------------------------------------


def test_a_message_is_locked_as_the_standards_own_example_says() -> None:
    """RFC 8291, section 5."""

    def key(text: str) -> ec.EllipticCurvePrivateKey:
        return ec.derive_private_key(int.from_bytes(crypto.unb64(text)), crypto.CURVE)

    theirs = key("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94")
    locked = crypto.encrypt(
        b"When I grow up, I want to be a watermelon",
        point=crypto.public_point(theirs),
        secret=crypto.unb64("BTBZMqHH6r4Tts7J_aSIgg"),
        once=key("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"),
        salt=crypto.unb64("DGv6ra1nlYgDCS1FRnbzlw"),
    )
    assert crypto.b64(locked) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6"
        "TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


def _real(answers: list[int], heard: list[tuple[str, Mapping[str, str], bytes]]) -> Any:
    def transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> Any:
        heard.append((url, headers, body))
        return answers[min(len(heard) - 1, len(answers) - 1)], b""

    return sender.WebPushSender(
        key=crypto.server_key(b"k" * 32), subject="https://markx.example", timeout_seconds=1,
        transport=transport,
    )  # fmt: skip


def test_only_this_phone_reads_it_and_its_service_knows_who_sends() -> None:
    browser, heard = Browser(1), []  # type: ignore[var-annotated]
    message = sender.Message(
        title="ትዕዛዝ", body="አዲስ " * 900, path="/am/orders/1", language="am", tag="t",
        lives=timedelta(minutes=5), urgent=True,
    )  # fmt: skip
    _real([201], heard).send(
        sender.Address(browser.endpoint, crypto.public_point(browser.key), browser.secret), message
    )
    ((url, headers, body),) = heard
    assert url == browser.endpoint
    assert len(body) <= 4096
    said = browser.reads(body)
    assert (said["title"], said["path"], said["tag"]) == ("ትዕዛዝ", "/am/orders/1", "t")
    assert said["body"].endswith("አዲስ…")  # what is too long ends at a word
    assert (headers["TTL"], headers["Urgency"]) == ("300", "high")
    assert headers["Content-Encoding"] == "aes128gcm"
    scheme, rest = headers["Authorization"].split(" ", 1)
    parts = dict(one.strip().split("=", 1) for one in rest.split(","))
    head, claims, signature = parts["t"].split(".")
    assert scheme == "vapid"
    raw = crypto.unb64(signature)
    crypto.server_key(b"k" * 32).public_key().verify(
        encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])),
        f"{head}.{claims}".encode(),
        ec.ECDSA(hashes.SHA256()),
    )
    claimed = json.loads(crypto.unb64(claims))
    assert (claimed["aud"], claimed["sub"]) == (
        "https://fcm.googleapis.com",
        "https://markx.example",
    )
    assert datetime.now(UTC).timestamp() < claimed["exp"] <= datetime.now(UTC).timestamp() + 86_400


@pytest.mark.parametrize(
    ("status", "code"),
    [(404, "phone_gone"), (410, "phone_gone"), (403, "phone_signature_refused"), (413, "phone_refused"),
     (429, "rate_limited"), (503, "provider_unavailable")],
)  # fmt: skip
def test_what_a_service_answers_is_understood(status: int, code: str) -> None:
    browser = Browser(1)
    with pytest.raises(PhoneSendError) as failed:
        _real([status], []).send(
            sender.Address(browser.endpoint, crypto.public_point(browser.key), browser.secret),
            sender.Message(title="a", body="b", path="/", language="en", tag="t"),
        )
    assert failed.value.code == code


def test_a_service_that_says_nothing_does_not_keep_everybody_waiting() -> None:
    asked = []

    def silent(url: str, *_: Any) -> Any:
        asked.append(url)
        raise TimeoutError

    carrier = sender.WebPushSender(
        key=crypto.server_key(b"k" * 32), subject="https://a.example", timeout_seconds=1,
        transport=silent,
    )  # fmt: skip
    message = sender.Message(title="a", body="b", path="/", language="en", tag="t")
    codes = []
    for browser in (Browser(1), Browser(2), Browser(3, "updates.push.services.mozilla.com")):
        with pytest.raises(PhoneSendError) as failed:
            carrier.send(
                sender.Address(browser.endpoint, crypto.public_point(browser.key), browser.secret),
                message,
            )
        codes.append(failed.value.code)
    assert codes == ["timeout", "connection_failed", "timeout"]
    assert len(asked) == 2


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/a", "https://evil.example/fcm/send/a",
        "https://fcm.googleapis.com.evil.example/a", "https://fcm.googleapis.com@evil.example/a",
        "https://169.254.169.254/computeMetadata/v1/", "https://push.apple.com.evil.example/a",
        "https://fcm.googleapis.com:8443/a", "https://fcm.googleapis.com/", "https://api/internal",
        "https://evil.example\\.push.apple.com/a",
    ],
)  # fmt: skip
def test_the_server_calls_no_address_that_somebody_made_up(
    endpoint: str, bazaar: Bazaar, db: DbSession
) -> None:
    answer = bazaar.a.post("/phone/yes", json={**Browser(1).yes(), "endpoint": endpoint})
    assert (answer.status_code, error_code(answer)) == (400, "phone_cannot")
    assert db.scalar(select(func.count()).select_from(Phone)) == 0


# -- one way at a time -------------------------------------------------------------------------------


def test_a_buyer_without_telegram_hears_of_the_order_on_the_phone_and_not_by_email(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = _with_addresses(db, bazaar)
    code, browser = order["code"], Browser(1)
    buyer = order["buyer"]
    _work()
    assert _mails(email_on, BUYER) == [f"{BRAND}: Your order {code} was sent to the shop"]
    assert buyer.get("/me/news").json()["by"] == "email"
    assert _yes(buyer, browser) == {"key": phones.public_key(db), "on": True, "first": "phone"}

    _shop(bazaar, order, "confirm")
    _work()
    _shop(bazaar, order, "ready", "dispatch")
    _work()
    assert _titles() == [f"The shop accepted order {code}", f"Order {code} is on the way"]
    assert len(_mails(email_on, BUYER)) == 1  # only what came before the yes
    assert _ways(db, "order.seller_confirmed") == {
        "telegram": ("skipped", "no_telegram_linked"),
        "phone": ("accepted", None),
    }
    door = buyer.get(f"/me/orders/{order['id']}").json()
    assert buyer.get("/me/news").json()["by"] == "phone"
    assert door["seller_orders"][0]["handover_code"]
    for one in _shown():
        assert one["path"] == f"/en/orders/{order['id']}"
        for secret in [*PRIVATE, door["seller_orders"][0]["handover_code"], "+2519", "091155"]:
            assert secret not in json.dumps(one, ensure_ascii=False), secret


def test_whoever_has_telegram_hears_it_there_alone(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = _with_addresses(db, bazaar, telegram_id=700_203_001)
    _yes(order["buyer"], Browser(1))
    _shop(bazaar, order, "confirm")
    _work()
    assert "order.seller_confirmed" in _in_telegram(700_203_001)
    assert _titles() == []
    assert _mails(email_on, BUYER) == []


def test_when_telegram_says_no_the_phone_says_it_and_then_the_email(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = _with_addresses(db, bazaar, telegram_id=700_203_001)
    browser = Browser(1)
    _yes(order["buyer"], browser)
    _work()
    _telegram_says(monkeypatch, (PushErrorCode.RECIPIENT_BLOCKED, NO))
    _shop(bazaar, order, "confirm")
    _work()
    assert _titles() == [f"The shop accepted order {order['code']}"]
    assert _mails(email_on, BUYER) == []
    # The browser was removed from the phone: it is forgotten, and the same news goes by email.
    _phones_say(monkeypatch, PhoneErrorCode.GONE)
    _shop(bazaar, order, "ready", "dispatch")
    _work()
    assert _mails(email_on, BUYER) == [f"{BRAND}: Order {order['code']} is on the way"]
    assert _ways(db, "order.out_for_delivery") == {
        "telegram": ("failed", "recipient_blocked"),
        "phone": ("failed", "phone_gone"),
        "email": ("accepted", None),
    }
    assert db.scalar(select(func.count()).select_from(Phone)) == 0


def test_what_a_phone_may_have_taken_never_comes_by_email_too(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = _with_addresses(db, bazaar)
    _yes(order["buyer"], Browser(1))
    _work()
    before = len(_mails(email_on, BUYER))
    asked = _phones_say(monkeypatch, PhoneErrorCode.TIMEOUT)
    _shop(bazaar, order, "confirm")
    now = datetime.now(UTC)
    for later in range(12):
        _work(now + timedelta(minutes=20 * later))
        if later == 0:  # whoever had it signs out: that makes no "certainly not" of it
            order["buyer"].post("/auth/sign-out")
    # Never a second time: a phone whose owner has put the first one away would show it again.
    assert len(asked) == 1
    assert len(_mails(email_on, BUYER)) == before
    assert _ways(db, "order.seller_confirmed")["phone"] == ("unknown", "timeout")


def test_a_service_that_is_away_for_minutes_costs_no_message(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = _with_addresses(db, bazaar)
    _yes(order["buyer"], Browser(1))
    _work()
    before = len(_mails(email_on, BUYER))
    asked = _phones_say(
        monkeypatch, PhoneErrorCode.PROVIDER_UNAVAILABLE, PhoneErrorCode.CONNECTION_FAILED, None
    )
    _shop(bazaar, order, "confirm")
    for later in range(4):
        _work(datetime.now(UTC) + timedelta(minutes=5 * later))
    assert len(asked) == 3
    assert _ways(db, "order.seller_confirmed")["phone"] == ("accepted", None)
    assert len(_mails(email_on, BUYER)) == before


def test_whoever_has_only_the_phone_is_tried_on_for_a_day(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = _order(bazaar)
    _yes(order["buyer"], Browser(1))
    _work()
    asked = _phones_say(monkeypatch, *[PhoneErrorCode.PROVIDER_UNAVAILABLE] * 10, None)
    _shop(bazaar, order, "confirm")
    for later in range(16):
        _work(datetime.now(UTC) + timedelta(minutes=20 * later))
    assert len(asked) == 11
    assert _ways(db, "order.seller_confirmed")["phone"] == ("accepted", None)


def test_a_new_order_comes_every_way_that_the_shop_has(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    _set(db, A_PHONE, SHOP, telegram_id=700_203_002)
    one, two = Browser(1), Browser(2)
    _yes(bazaar.a, one)
    # A second phone of the same person, signed in there on its own.
    other = ApiClient(ip="203.0.113.77")
    other.sign_in(A_PHONE)
    _yes(other, two)
    order = _order(bazaar)
    _work()
    code = order["code"]
    assert _in_telegram(700_203_002) == ["order.placed_for_seller"]
    assert _titles(one) == _titles(two) == [f"New order {code}: please answer"]
    (mail,) = [m for m in email_on.taken if m.recipient == SHOP]
    assert str(mail.message["Subject"]) == f"{BRAND}: New order {code}: please answer"
    # It does not say that Telegram failed: it did not.
    assert "could not" not in mail.part("plain")
    said = _shown(one)[0]
    assert said["path"] == f"/en/seller/{bazaar.a_id}/orders/{order['part']}"
    assert "Products: " in said["body"]
    assert (said["urgent"], 0 < said["ttl"] <= 86_400) == (True, True)
    # Everything after it comes one way.
    gone = order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{order['part']}/cancel", json={"reason": None}
    )
    assert gone.status_code == 200, gone.text
    _work()
    assert _in_telegram(700_203_002)[1:] == ["order.cancelled_by_buyer"]
    assert len(_titles()) == 2
    assert len(_mails(email_on, SHOP)) == 1


def test_a_phone_that_failed_gets_it_later_and_the_other_one_not_again(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(db, A_PHONE)
    _yes(bazaar.a, Browser(1))
    other = ApiClient(ip="203.0.113.77")
    other.sign_in(A_PHONE)
    _yes(other, Browser(2))
    asked = _phones_say(monkeypatch, None, PhoneErrorCode.RATE_LIMITED, None)
    _order(bazaar)
    _work()
    assert _ways(db, "order.placed_for_seller")["phone"] == ("retrying", "rate_limited")
    for later in range(3):
        _work(datetime.now(UTC) + timedelta(minutes=2 * later))
    assert len(asked) == 3


# -- whose phone it is --------------------------------------------------------------------------------


def test_nobody_hears_the_news_of_whoever_signed_out_there(bazaar: Bazaar, db: DbSession) -> None:
    order = _order(bazaar)
    _work()
    buyer, browser = order["buyer"], Browser(1)
    _set(db, "0" + str(buyer.get("/me").json()["phone"]).removeprefix("+251"))
    _yes(buyer, browser)
    assert buyer.post("/auth/sign-out").status_code == 200
    _shop(bazaar, order, "confirm")
    _work()
    assert _titles() == []
    # Whoever signs in there next hears nothing before their own yes.
    next_one = bazaar.a
    assert next_one.post("/phone/here", json={"endpoint": browser.endpoint}).json()["on"] is False
    _order(bazaar)
    _work()
    assert _titles() == []
    _yes(next_one, browser)
    _order(bazaar)
    _work()
    assert len(_titles(browser)) == 1
    # And one press ends it.
    assert next_one.post("/phone/no", json={"endpoint": browser.endpoint}).json()["on"] is False
    _order(bazaar)
    _work()
    assert len(_titles(browser)) == 1


def test_a_sign_in_that_ended_by_itself_ends_it_too(bazaar: Bazaar, db: DbSession) -> None:
    _set(db, A_PHONE)
    _yes(bazaar.a, Browser(1))
    db.execute(update(Session).values(idle_expires_at=func.now()))
    db.commit()
    assert phones.of_account(db, _user(db, A_PHONE).id) == []
    assert phones.clean_up(db, datetime.now(UTC)) == 0  # not on the same day
    assert db.scalar(select(func.count()).select_from(Phone).where(Phone.user_id.is_(None))) == 1
    assert phones.clean_up(db, datetime.now(UTC) + timedelta(days=2)) == 1


def test_only_the_five_phones_that_said_yes_last_hear_it(bazaar: Bazaar, db: DbSession) -> None:
    for n in range(phones.PHONES_OF_AN_ACCOUNT + 2):
        _yes(bazaar.a, Browser(n + 1))
    there = phones.of_account(db, _user(db, A_PHONE).id)
    assert [one.endpoint[-1] for one in there] == ["3", "4", "5", "6", "7"]


def test_a_phone_that_said_yes_at_another_address_hears_nothing(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    """After the day of the domain: the old icon and the new one would both say it."""
    order = _with_addresses(db, bazaar)
    _yes(order["buyer"], Browser(1))
    db.execute(update(Phone).values(origin="https://before.example"))
    db.commit()
    _shop(bazaar, order, "confirm")
    _work()
    assert _titles() == []
    assert f"{BRAND}: The shop accepted order {order['code']}" in _mails(email_on, BUYER)
    db.execute(update(Phone).values(origin=get_config().public_origin, key_ref="0" * 16))
    db.commit()
    assert phones.of_account(db, order["buyer"].get("/me").json()["id"]) == []


def test_a_browser_that_changed_its_address_says_so_itself(bazaar: Bazaar, db: DbSession) -> None:
    _set(db, A_PHONE)
    before, after = Browser(1), Browser(2)
    _yes(bazaar.a, before)
    anybody = ApiClient()
    for known in ("https://fcm.googleapis.com/fcm/send/nobody", before.endpoint):
        answer = anybody.post("/phone/moved", json={"before": known, **after.given})
        assert answer.json() == {"ok": True}
    _order(bazaar)
    _work()
    assert (len(_titles(before)), len(_titles(after))) == (0, 1)


def test_one_setting_switches_all_of_it_off(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    order = _with_addresses(db, bazaar)
    _yes(order["buyer"], Browser(1))
    settings_store.set_setting(db, "phone.enabled", False)
    db.commit()
    assert order["buyer"].get("/phone").json() == {"key": None, "on": False, "first": "email"}
    answer = order["buyer"].post("/phone/yes", json=Browser(2).yes())
    assert (answer.status_code, error_code(answer)) == (409, "phone_off")
    _shop(bazaar, order, "confirm")
    _work()
    assert _titles() == []
    assert f"{BRAND}: The shop accepted order {order['code']}" in _mails(email_on, BUYER)


# -- an order without an account ----------------------------------------------------------------------


def _keep(order: Kept, browser: Browser, link: dict[str, Any] | None = None) -> Any:
    return ApiClient(ip="198.51.100.7").post(
        f"{order.route}/keep/phone", params=link or order.link, json=browser.yes()
    )


def test_a_guest_hears_of_the_order_on_the_phone(bazaar: Bazaar, db: DbSession) -> None:
    order, browser = Kept(bazaar, db), Browser(1)
    assert order.state()["phone_key"] == phones.public_key(db)
    assert order.state()["on_a_phone"] is False
    answer = _keep(order, browser)
    assert answer.status_code == 200, answer.text
    assert answer.json()["on_a_phone"] is True
    for step in ("confirm", "ready", "dispatch"):
        assert (
            bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order.part}/{step}", json={}).status_code
            == 200
        )
        _work()
    assert _titles(browser) == [
        f"The shop accepted order {order.code}", f"Order {order.code} is on the way",
    ]  # fmt: skip
    # Pressed, it opens this order, without an account.
    path, _, query = _shown(browser)[0]["path"].partition("?")
    assert path == f"/en/track/{order.order.id}"
    shown = ApiClient().get(
        f"/track/{order.order.id}", params=dict(p.split("=") for p in query.split("&"))
    )
    assert shown.status_code == 200, shown.text
    code = shown.json()["seller_orders"][0]["handover_code"]
    assert code
    assert code not in json.dumps(_shown(browser))
    # One press on the page ends it.
    assert answer.json()["on_this_phone"] is True
    here, no = f"{order.route}/keep/phone/here", f"{order.route}/keep/phone/no"
    another = {"endpoint": Browser(2).endpoint}
    seen = ApiClient().post(here, params=order.link, json=another).json()
    assert (seen["on_a_phone"], seen["on_this_phone"]) == (True, False)
    # Another phone ends nothing of this one.
    assert ApiClient().post(no, params=order.link, json=another).json()["on_a_phone"] is True
    ended = ApiClient().post(no, params=order.link, json={"endpoint": browser.endpoint})
    assert ended.json()["on_a_phone"] is False


def test_a_guests_news_come_one_way(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order, browser = Kept(bazaar, db), Browser(1)
    assert order.by_email().status_code == 200
    assert _keep(order, browser).status_code == 200
    _work()
    mails = len(email_on.taken)
    assert (
        bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order.part}/confirm", json={}).status_code
        == 200
    )
    _work()
    assert len(_titles(browser)) == 1
    assert len(email_on.taken) == mails
    # The phone is gone: it is forgotten, and what comes next comes by email.
    _phones_say(monkeypatch, PhoneErrorCode.GONE)
    for step in ("ready", "dispatch"):
        assert (
            bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order.part}/{step}", json={}).status_code
            == 200
        )
    _work()
    assert len(email_on.taken) == mails + 1
    db.rollback()
    kept = db.scalars(select(KeptOrder).where(KeptOrder.channel == "phone")).one()
    assert kept.phone_id is None
    assert order.state()["on_a_phone"] is False
    said = db.scalars(select(KeptOrderNews).where(KeptOrderNews.kept_order_id == kept.id)).all()
    assert sorted((one.status, one.reason) for one in said) == [
        ("accepted", None), ("failed", "phone_gone"),
    ]  # fmt: skip


def test_whoever_got_the_link_by_mistake_takes_no_phone_away_and_loses_the_own(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn
) -> None:
    """As with a Telegram (D-174)."""
    order, guest, stranger = Kept(bazaar, db), Browser(1), Browser(2)
    assert order.by_email("wrong@example.com").status_code == 200
    _work()
    html = email_on.taken[-1].part("html")
    query = html.split(f"/track/{order.order.id}?")[1].split('"')[0].replace("&amp;", "&")
    link = dict(p.split("=") for p in query.split("&"))
    assert _keep(order, stranger, link).status_code == 200
    # Corrected: the stranger's link has ended, and with it the stranger's phone.
    assert order.by_email("right@example.com").status_code == 200
    assert _keep(order, stranger, link).status_code == 404
    assert order.state()["on_a_phone"] is False
    confirmed = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order.part}/confirm", json={})
    assert confirmed.status_code == 200
    _work()
    assert _titles(stranger) == []
    assert _keep(order, guest).status_code == 200
    _work()
    html = email_on.taken[-1].part("html")
    query = html.split(f"/track/{order.order.id}?")[1].split('"')[0].replace("&amp;", "&")
    refused = _keep(order, stranger, dict(p.split("=") for p in query.split("&")))
    assert (refused.status_code, error_code(refused)) == (409, "order_on_another_phone")
    # Nor does it end the news on the guest's own phone.
    link = dict(p.split("=") for p in query.split("&"))
    no = ApiClient().post(
        f"{order.route}/keep/phone/no", params=link, json={"endpoint": stranger.endpoint}
    )
    assert no.status_code == 200
    assert order.state()["on_a_phone"] is True


def test_a_buyers_link_that_was_passed_on_keeps_nothing(bazaar: Bazaar, db: DbSession) -> None:
    """A signed-in buyer has an account: whoever got the link of the order hears nothing by it."""
    order = _order(bazaar)
    stored = db.get(Order, uuid.UUID(order["id"]))
    assert stored is not None
    path, _, query = issue_tracking_link(stored).path.partition("?")
    answer = ApiClient().post(
        path.removeprefix("/api/v1") + "/keep/phone",
        params=dict(p.split("=") for p in query.split("&")), json=Browser(1).yes(),
    )  # fmt: skip
    assert answer.status_code == 404
    assert db.scalar(select(func.count()).select_from(Phone)) == 0


# -- what the independent review found ---------------------------------------------------------------


def _passes(db: DbSession, times: int) -> None:
    """The worker comes by again and again, each time when whatever waits is due."""
    for _ in range(times):
        db.execute(update(Outbox).where(Outbox.status == "pending").values(run_after=func.now()))
        # Whether Telegram is away is looked at every few minutes.
        for one in (NotificationDelivery, KeptOrderNews):
            db.execute(update(one).values(updated_at=one.updated_at - timedelta(minutes=11)))
        db.commit()
        drain(limit=None)


def test_a_worker_that_was_stopped_in_the_middle_sends_nothing_twice(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = _with_addresses(db, bazaar)
    _yes(order["buyer"], Browser(1))
    _work()
    mails = len(_mails(email_on, BUYER))
    _shop(bazaar, order, "confirm")
    send = news.to_each

    def killed(*every: Any) -> Any:
        send(*every)
        raise RuntimeError("stopped before it was written down")

    monkeypatch.setattr(news, "to_each", killed)
    _passes(db, 2)
    monkeypatch.setattr(news, "to_each", send)
    order["buyer"].post("/auth/sign-out")
    _passes(db, 4)
    assert _titles().count(f"The shop accepted order {order['code']}") == 1
    assert len(_mails(email_on, BUYER)) == mails
    assert _ways(db, "order.seller_confirmed")["phone"] == ("unknown", "interrupted")


@pytest.mark.parametrize("answer", [PhoneErrorCode.GONE, PhoneErrorCode.REFUSED])
def test_when_telegram_was_only_away_and_no_phone_took_it_telegram_is_tried_on(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch, answer: PhoneErrorCode
) -> None:
    order = _order(bazaar)
    _set(db, _buyers_phone(order), telegram_id=700_203_005)
    _yes(order["buyer"], Browser(1))
    _work()
    with monkeypatch.context() as away:
        _telegram_says(away, (PushErrorCode.PROVIDER_UNAVAILABLE, NO))
        asked = _phones_say(away, answer)
        _shop(bazaar, order, "confirm")
        _passes(db, 14)
        assert len(asked) == 1
    _passes(db, 2)
    assert _in_telegram(700_203_005).count("order.seller_confirmed") == 1
    assert _titles() == []


@pytest.mark.parametrize("answer", [PhoneErrorCode.GONE, PhoneErrorCode.REFUSED])
def test_a_guest_is_tried_on_in_telegram_too(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch, answer: PhoneErrorCode
) -> None:
    order = Kept(bazaar, db)
    order.start(700_203_009)
    assert _keep(order, Browser(1)).status_code == 200
    _passes(db, 1)
    with monkeypatch.context() as away:
        _telegram_says(away, (PushErrorCode.PROVIDER_UNAVAILABLE, NO))
        away.setattr("markx.kept.news.get_push_sender", push_sender.get_push_sender)
        asked = _phones_say(away, answer)
        order.shop("confirm")
        _passes(db, 14)
        assert len(asked) == 1
    _passes(db, 2)
    assert _in_telegram(700_203_009).count("order.seller_confirmed") == 1
    assert _titles() == []


def test_a_new_order_is_tried_on_in_telegram_when_the_phone_did_not_take_it(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(db, A_PHONE, telegram_id=700_203_006)
    _yes(bazaar.a, Browser(1))
    with monkeypatch.context() as away:
        _telegram_says(away, (PushErrorCode.PROVIDER_UNAVAILABLE, NO))
        _phones_say(away, PhoneErrorCode.REFUSED)
        _order(bazaar)
        _passes(db, 12)
    _passes(db, 2)
    assert _in_telegram(700_203_006) == ["order.placed_for_seller"]


def test_a_phone_is_tried_on_for_a_day_where_telegram_takes_nothing(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whoever stopped the bot has no other way than the phone, whatever number they have there."""
    order, guest = _order(bazaar), Kept(bazaar, db)
    _set(db, _buyers_phone(order), telegram_id=700_203_010)
    _set(db, A_PHONE, telegram_id=700_203_011)
    guest.start(700_203_012)
    buyers, shops, guests = Browser(1), Browser(2), Browser(3)
    _yes(order["buyer"], buyers)
    _yes(bazaar.a, shops)
    assert _keep(guest, guests).status_code == 200
    _passes(db, 2)
    with monkeypatch.context() as away:
        _telegram_says(away, (PushErrorCode.RECIPIENT_BLOCKED, NO))
        away.setattr("markx.kept.news.get_push_sender", push_sender.get_push_sender)
        with away.context() as down:
            asked = _phones_say(down, PhoneErrorCode.PROVIDER_UNAVAILABLE)
            _shop(bazaar, order, "confirm")
            guest.shop("confirm")
            new = _order(bazaar)
            _passes(db, 12)
            assert len(asked) > 3 * news.TRIES
        _passes(db, 1)
    assert _titles(buyers).count(f"The shop accepted order {order['code']}") == 1
    assert _titles(guests).count(f"The shop accepted order {guest.code}") == 1
    assert _titles(shops).count(f"New order {new['code']}: please answer") == 1


def test_a_new_order_rather_comes_twice_than_never(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(db, A_PHONE)
    _yes(bazaar.a, Browser(1))
    with monkeypatch.context() as once:
        asked = _phones_say(once, PhoneErrorCode.TIMEOUT, None)
        _order(bazaar)
        _passes(db, 3)
    assert len(asked) == 2
    assert _ways(db, "order.placed_for_seller")["phone"] == ("accepted", None)
    # And not for ever, where no answer comes at all.
    asked = _phones_say(monkeypatch, PhoneErrorCode.TIMEOUT)
    _order(bazaar)
    _passes(db, 20)
    assert len(asked) == news.TRIES


def test_a_signature_that_is_refused_forgets_no_phone(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clock of the server that is wrong would otherwise take the news from everybody."""
    order = _order(bazaar)
    for n in (1, 2, 3):
        _yes(order["buyer"], Browser(n))
    _work()
    asked = _phones_say(monkeypatch, *[PhoneErrorCode.NOT_SIGNED] * 3, None)
    _shop(bazaar, order, "confirm")
    for later in range(3):
        _work(datetime.now(UTC) + timedelta(minutes=5 * later))
    assert len(asked) == 6  # and once the clock is right, each has it
    assert db.scalar(select(func.count()).select_from(Phone)) == 3


def test_whoever_was_taken_out_of_a_shop_hears_nothing_of_its_orders(
    bazaar: Bazaar, db: DbSession
) -> None:
    member = ApiClient(ip="203.0.113.78")
    member.sign_in("0911777088")
    join_team(bazaar.a, bazaar.a_id, member)
    phone = Browser(4)
    _yes(member, phone)
    _order(bazaar)
    db.execute(
        update(SellerMember)
        .where(SellerMember.user_id == uuid.UUID(member.get("/me").json()["id"]))
        .values(is_active=False)
    )
    db.commit()
    _work()
    assert _titles(phone) == []


def test_news_that_are_no_longer_true_wake_nobody(bazaar: Bazaar, db: DbSession) -> None:
    order = _order(bazaar)
    _yes(bazaar.a, Browser(1))
    second = _order(bazaar)
    for one in (order, second):
        _shop(bazaar, one, "confirm")  # answered before the worker came by
    _work()
    assert [title for title in _titles(Browser(1)) if title.startswith("New order")] == []


def test_the_page_of_the_staff_says_no_yes_for_an_account(bazaar: Bazaar) -> None:
    answer = bazaar.staff.post("/phone/yes", json=Browser(1).yes())
    assert (answer.status_code, error_code(answer)) in {(409, "phone_cannot"), (403, "forbidden")}


def test_no_ends_only_the_own_phone_and_no_address_is_taken_from_another(
    bazaar: Bazaar, db: DbSession
) -> None:
    mine, theirs = Browser(1), Browser(2)
    _yes(bazaar.a, mine)
    _yes(bazaar.b, theirs)
    assert bazaar.b.post("/phone/no", json={"endpoint": mine.endpoint}).status_code == 200
    # An address that another phone has already is not moved onto.
    ApiClient().post("/phone/moved", json={"before": theirs.endpoint, **mine.given})
    db.rollback()
    assert {one.endpoint: one.user_id for one in db.scalars(select(Phone))} == {
        mine.endpoint: _user(db, A_PHONE).id,
        theirs.endpoint: uuid.UUID(bazaar.b.get("/me").json()["id"]),
    }


def test_what_a_guests_phone_may_have_goes_no_other_way(
    bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = Kept(bazaar, db)
    assert order.by_email().status_code == 200
    assert _keep(order, Browser(1)).status_code == 200
    _work()
    mails = len(email_on.taken)
    asked = _phones_say(monkeypatch, PhoneErrorCode.TIMEOUT)
    confirmed = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order.part}/confirm", json={})
    assert confirmed.status_code == 200
    _work()
    settings_store.set_setting(db, "phone.enabled", False)
    db.commit()
    for later in range(6):
        _work(datetime.now(UTC) + timedelta(minutes=20 * later))
    assert len(asked) == 1
    assert len(email_on.taken) == mails


def test_a_guests_phone_that_changed_while_it_was_sent_gets_nothing(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    order, first, second = Kept(bazaar, db), Browser(1), Browser(2)
    assert _keep(order, first).status_code == 200
    confirmed = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order.part}/confirm", json={})
    assert confirmed.status_code == 200
    of_order = phones.of_order

    def meanwhile(session: DbSession, kept: KeptOrder) -> Any:
        found = of_order(session, kept)
        monkeypatch.setattr(phones, "of_order", of_order)
        assert _keep(order, second).status_code == 200
        return found

    monkeypatch.setattr(phones, "of_order", meanwhile)
    _work()
    assert _titles(first) == []


def test_the_daily_clean_up_keeps_the_phone_of_a_guest(bazaar: Bazaar, db: DbSession) -> None:
    order = Kept(bazaar, db)
    assert _keep(order, Browser(1)).status_code == 200
    assert phones.clean_up(db, datetime.now(UTC) + timedelta(days=9)) == 0


# -- the words, the key ------------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "am"])
def test_every_news_has_a_title_in_both_languages(language: str) -> None:
    for template in news.TEMPLATES | {"order.handover_code_reissued"}:
        said = news.title(template, "ABC123", language)
        assert said
        assert "{" not in said
    assert order_email_texts.BY_EMAIL | set(texts.ORDER_TEXTS) <= news.TEMPLATES


def test_every_way_is_asked_for_with_the_order_itself(bazaar: Bazaar, db: DbSession) -> None:
    assert delivery.EVERY_WAY == service.EVERY_WAY == {order_email_texts.NEW_ORDER}


KEY = base64.urlsafe_b64encode(b"\x07" * 32).decode()


def _server(**more: Any) -> Config:
    return Config(_env_file=None, env="production", secret_key="s" * 40, cookie_secure=True,
                  public_origin="https://markx.example", **more)  # type: ignore[call-arg]  # fmt: skip


def test_the_key_is_the_servers_own_and_in_no_copy() -> None:
    assert Config(push_key=SecretStr(KEY)).phone_provider == "web_push"
    assert Config(push_key="").phone_provider == "fake"  # type: ignore[arg-type]
    for wrong in ("short", KEY[:-2], "change-me-change-me-change-me-change-me-aaaaa", KEY + "x"):
        with pytest.raises(ValidationError):
            Config(push_key=SecretStr(wrong))
    with pytest.raises(ValidationError):
        Config(phone_push_provider="web_push")
    # No copy of the server's settings takes the file along.
    assert "push.env" not in escrow.ITEMS
