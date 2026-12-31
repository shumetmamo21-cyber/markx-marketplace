"""The fixes of the outside review of pull request #27 (D-119, "The fixes of
the outside review"; docs/reports/2026-12-09-pr27-independent-review.md).

D1: a stranger could lock a person out. Twenty wrong passwords for an email
address, from anywhere, shut its owner out for an hour, a staff recovery
code included. D2: the staff recovery tool could hand an account to whoever
holds its recycled phone number (rule 2a of D-101).

The review's six demonstrations come first, turned into guards: the first
four fail on the pull request's commit `ece22dc` and pass since; the last
two checked what was already right and still do. Then each of the
founder's rules has its own tests.
"""

from __future__ import annotations

import statistics
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import telegram_sign_in
from markx.accounts.models import (
    AccountRecoveryCode,
    KnownBrowser,
    StaffMember,
    StaffRole,
    User,
)
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.core.settings_am import DESCRIPTIONS_AM
from markx.notifications.models import Notification
from markx.ops import retention
from markx.orders.deadlines import ADDIS_ABABA
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import (
    NEW_PASSWORD,
    PASSWORD,
    RIDER,
    _answer,
    _buyer_with_an_order,
    _check,
    _code_for,
    _let_the_wait_pass,
    _lookup,
    _recover,
    _register,
    _registered,
    _set,
    _sign_in,
    _usable_code,
    _user,
)
from tests.bazaar import ADMIN, Bazaar
from tests.conftest import ApiClient, error_code, latest_code, let_resend_cooldown_pass
from tests.factories import (
    add_to_cart,
    address_body,
    checkout,
    join_team,
    make_seller,
    staff_client,
    telegram_init_data,
)

EMAIL = "abebe@example.com"
SUPPORT = "0911000310"
OPS = "0911000312"
A_TG = 720_400_100
STRANGER_TG = 720_400_999
PHONE = "251911667788"
SMS_PHONE = "0911445566"
SMS_PHONE_FROM_TELEGRAM = "251911445566"  # the same number, as Telegram shares it
WRONG = "a wrong guess here"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _staff_id(staff: ApiClient) -> str:
    return str(staff.get("/me").json()["id"])


def _waiting_code_id(staff: ApiClient) -> str:
    waiting = staff.get("/admin/accounts/recovery-codes").json()
    assert len(waiting) == 1, waiting
    return str(waiting[0]["code_id"])


def _told(db: DbSession, email: str = EMAIL) -> list[str]:
    return list(
        db.scalars(
            select(Notification.template).where(Notification.user_id == _user(db, email).id)
        ).all()
    )


def _buy(bazaar: Bazaar, client: ApiClient) -> dict[str, Any]:
    """The signed-in `client` buys one phone from the bazaar's shop Alpha."""
    address = client.post("/me/addresses", json=address_body(bazaar.area_id))
    assert address.status_code == 201, address.text
    add_to_cart(client, bazaar.a128["id"], 1)
    placed = checkout(client, str(address.json()["id"]), RIDER)
    assert placed.status_code == 201, placed.text
    return dict(placed.json())


# == the review's demonstrations, turned into guards ========================================


def test_review_1_an_outsider_no_longer_locks_the_owner_out() -> None:
    """Demonstration 1 (D1): five wrong guesses from each of four networks,
    with the default settings, refused the owner's right password
    everywhere for an hour."""
    owner_home = ApiClient(ip="192.0.2.10")
    assert _register(owner_home).status_code == 201
    for net in ("198.51.100.7", "203.0.113.7", "100.64.1.7", "172.16.5.7"):
        stranger = ApiClient(ip=net)
        for _ in range(5):
            assert _sign_in(stranger, password=WRONG).status_code == 401
        # The stranger has paused only themselves.
        paused = _sign_in(stranger)
        assert (paused.status_code, error_code(paused)) == (429, "password_sign_in_paused")
    # The owner, from their own network in a browser new to the account,
    # with the right password: in.
    assert _sign_in(ApiClient(ip="192.0.2.10")).status_code == 200
    # From a phone on a sixth network: in.
    assert _sign_in(ApiClient(ip="10.20.30.40")).status_code == 200
    # In their own browser, as often as they like.
    for _ in range(3):
        assert _sign_in(owner_home).status_code == 200


def test_review_2_an_outsider_never_blocks_the_genuine_staff_code(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Demonstration 2 (D1): the same lock refused the code staff had just
    given the owner."""
    _, order = _buyer_with_an_order(bazaar, ip="192.0.2.11")
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    for net in ("198.51.100.8", "203.0.113.8", "100.64.1.8", "172.16.5.8"):
        stranger = ApiClient(ip=net)
        for _ in range(5):
            assert _sign_in(stranger, password=WRONG).status_code == 401
    recovered = ApiClient(ip="192.0.2.11").post(
        "/auth/email/recover",
        json={"email": EMAIL, "code": code, "new_password": "the owners new secret"},
    )
    assert recovered.status_code == 200, recovered.text


@pytest.mark.usefixtures("telegram_linking")
def test_review_3_no_code_for_an_account_with_a_telegram_account(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Demonstration 3 (D2): the tool showed the phone number, told staff
    to ask for it, and made a code for an account with Telegram connected;
    the holder of the recycled number got in."""
    a = ApiClient(ip="192.0.2.20")
    tg.sign_in(a, A_TG, PHONE)
    assert a.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    order = _buy(bazaar, a)
    # The number is recycled to a stranger. Rule 2a holds for Telegram.
    stranger = ApiClient(ip="203.0.113.20")
    tg.open_link(tg.start(stranger), STRANGER_TG)
    shared = tg.share_phone(STRANGER_TG, PHONE)
    assert tg.words_of(shared) == telegram_sign_in.REPLIES["code"]
    assert tg.type_code(stranger, shared).json()["reason"] == "phone_on_other_telegram"
    # The stranger calls support. The tool shows no phone number at all.
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    looked_up = _lookup(support)
    found = looked_up.json()
    assert "phone_masked" not in found
    assert "+251" not in looked_up.text
    assert "••••" not in looked_up.text
    assert found["telegram_connected"] is True
    assert found["refusal"] == "recovery_through_telegram"
    # No code, even with every detail of A's order right: A recovers alone.
    made = _code_for(support, found["user_id"], _check(order))
    assert (made.status_code, error_code(made)) == (409, "recovery_through_telegram")
    # The same after "Disconnect Telegram": the account still belongs to A's.
    assert a.delete("/me/telegram").status_code == 200
    assert _lookup(support).json()["telegram_connected"] is False
    again = _code_for(support, found["user_id"], _check(order))
    assert (again.status_code, error_code(again)) == (409, "recovery_through_telegram")
    assert db.scalar(select(AccountRecoveryCode)) is None
    assert a.get("/me").status_code == 200


@pytest.mark.usefixtures("telegram_linking")
def test_review_4_after_a_staff_code_no_other_telegram_takes_the_account(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Demonstration 4 (D2): whoever got in with a staff code bound their
    own Telegram account to the account for good, and took it back later."""
    _, order = _buyer_with_an_order(bazaar, ip="192.0.2.30")
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    user_id = _lookup(support).json()["user_id"]
    code = _usable_code(db, support, bazaar.staff, order)
    taker = ApiClient(ip="203.0.113.30")
    assert _recover(taker, code).status_code == 200
    # The person who used the code connects no Telegram account for 7 days.
    link = taker.post("/me/telegram/link")
    assert (link.status_code, error_code(link)) == (409, "telegram_connect_waiting")
    until = datetime.fromisoformat(link.json()["error"]["details"]["until"])
    assert timedelta(days=6, hours=23) < until - datetime.now(UTC) <= timedelta(days=7)
    assert taker.get("/me").json()["telegram_connect_blocked_until"] is not None
    # Nor through the Mini App.
    mini = taker.post("/me/telegram", json={"init_data": telegram_init_data(STRANGER_TG)})
    assert (mini.status_code, error_code(mini)) == (409, "telegram_already_linked")
    db.rollback()
    user = db.get(User, uuid.UUID(user_id))
    assert user is not None
    assert (user.telegram_id, user.bound_telegram_id) == (None, None)
    # The owner, told in the app, gets a second code and a new password; the
    # taker's Telegram account opens nothing of theirs.
    second = _usable_code(db, support, bazaar.staff, order)
    owner = ApiClient(ip="192.0.2.30").post(
        "/auth/email/recover",
        json={"email": EMAIL, "code": second, "new_password": "the owners new secret"},
    )
    assert owner.status_code == 200, owner.text
    signed = tg.sign_in(ApiClient(ip="203.0.113.31"), STRANGER_TG, "251911778899")
    assert signed["me"]["id"] != user_id
    assert signed["is_new_account"] is True


def test_review_5_an_unknown_address_and_a_wrong_password_take_about_the_same_time(
    db: DbSession,
) -> None:
    """Demonstration 5 (check 2, right before the fixes and still): the time
    of an answer does not say whether an address has an account."""
    _set(db, "auth.password_failures_before_pause", 100)  # its maximum
    _set(db, "auth.password_failures_per_network", 1000)
    _set(db, "auth.password_failures_per_account_per_hour", 1000)
    _set(db, "auth.password_attempts_per_ip_per_hour", 10000)
    _set(db, "auth.password_attempts_per_network_per_hour", 100000)
    assert _register(ApiClient(ip="192.0.2.40")).status_code == 201
    known: list[float] = []
    unknown: list[float] = []
    client = ApiClient(ip="192.0.2.41")
    for i in range(40):
        for email, times in ((EMAIL, known), (f"nobody{i}@example.com", unknown)):
            start = time.perf_counter()
            answer = _sign_in(client, password=WRONG, email=email)
            times.append(time.perf_counter() - start)
            assert answer.status_code == 401
    k, u = statistics.median(known), statistics.median(unknown)
    assert abs(k - u) / k < 0.15, (k, u)


def test_review_6_the_routes_keep_the_request_forgery_checks(bazaar: Bazaar, db: DbSession) -> None:
    """Demonstration 6 (check 8), with the routes the fixes added."""
    owner = ApiClient(ip="192.0.2.50")
    assert _register(owner).status_code == 201
    bare = ApiClient(ip="192.0.2.51", send_client_header=False)
    for path, body in (
        ("/auth/email/sign-in", {"email": EMAIL, "password": PASSWORD}),
        ("/auth/email/register", {"name": "X", "email": "x@example.com", "password": PASSWORD}),
        ("/auth/email/recover", {"email": EMAIL, "code": "1" * 16, "new_password": PASSWORD}),
        ("/auth/otp/request", {"phone": SMS_PHONE}),
    ):
        answer = bare.post(path, json=body)
        assert answer.status_code == 403, (path, answer.text)
        assert error_code(answer) == "csrf_header_missing"
    foreign = owner.post(
        "/auth/email/sign-in", json={"email": EMAIL, "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )  # fmt: skip
    assert error_code(foreign) == "csrf_origin_mismatch"
    owner.send_csrf = False
    for path, body in (
        ("/me/password", {"current_password": PASSWORD, "new_password": NEW_PASSWORD}),
        ("/me/email", {"email": "y@example.com", "password": PASSWORD}),
        ("/me/recovery/cancel", {}),
    ):
        answer = owner.post(path, json=body)
        assert error_code(answer) == "csrf_token_invalid", (path, answer.text)
    # The staff routes of the fixes, from a staff session without its token.
    bazaar.staff.send_csrf = False
    some_id = uuid.uuid4()
    for path in (
        f"/admin/accounts/{some_id}/recovery-code",
        f"/admin/accounts/recovery-codes/{some_id}/approve",
        f"/admin/accounts/recovery-codes/{some_id}/reject",
    ):
        answer = bazaar.staff.post(path, json={})
        assert error_code(answer) == "csrf_token_invalid", (path, answer.text)


# == D1: wrong passwords stop only the place they come from ===================================


def test_wrong_passwords_pause_the_address_and_network_they_come_from_for_that_account(
    db: DbSession,
) -> None:
    _registered()
    _registered("other@example.com", ip="203.0.113.12")
    # Ten wrong passwords from ten addresses of one network (PROVISIONAL P-119-13).
    for i in range(10):
        assert _sign_in(ApiClient(ip=f"198.51.100.{20 + i}"), password=WRONG).status_code == 401
    paused = _sign_in(ApiClient(ip="198.51.100.99"))
    assert (paused.status_code, error_code(paused)) == (429, "password_sign_in_paused")
    # For that account only: another account signs in from that network.
    assert _sign_in(ApiClient(ip="198.51.100.98"), email="other@example.com").status_code == 200
    # From that network only: the owner signs in from another one.
    assert _sign_in(ApiClient(ip="192.0.2.60")).status_code == 200


def test_a_browser_that_signed_in_before_is_never_locked_out_by_other_peoples_tries(
    db: DbSession,
) -> None:
    owner = _registered(ip="203.0.113.80")
    # Strangers behind the same address (a shared connection), on the same
    # network, and from everywhere else.
    for _ in range(5):
        assert _sign_in(ApiClient(ip="203.0.113.80"), password=WRONG).status_code == 401
    for i in range(10):
        _sign_in(ApiClient(ip=f"203.0.113.{100 + i}"), password=WRONG)
    for i in range(10):
        _sign_in(ApiClient(ip=f"10.{i}.0.1"), password=WRONG)
    stranger = _sign_in(ApiClient(ip="203.0.113.80"))
    assert (stranger.status_code, error_code(stranger)) == (429, "password_sign_in_paused")
    # The owner's own browser, at that very address: in, every time.
    for _ in range(3):
        assert _sign_in(owner).status_code == 200


def test_a_known_browser_is_still_paused_by_its_own_wrong_passwords() -> None:
    owner = _registered()
    for _ in range(5):
        assert _sign_in(owner, password="my own mistake").status_code == 401
    paused = _sign_in(owner)
    assert (paused.status_code, error_code(paused)) == (429, "password_sign_in_paused")
    # Its own pause: another browser at the same address signs in.
    assert _sign_in(ApiClient()).status_code == 200


def test_many_wrong_passwords_slow_new_browsers_and_never_the_owners_own(db: DbSession) -> None:
    owner = _registered()
    _set(db, "auth.sign_in_slow_seconds", 3600)  # PROVISIONAL P-119-14, one try an hour
    # Twenty wrong passwords (PROVISIONAL P-119-4) from twenty networks.
    for i in range(20):
        assert _sign_in(ApiClient(ip=f"10.{i}.4.1"), password=WRONG).status_code == 401
    # A browser new to the account: one try from its network, then it waits.
    assert _sign_in(ApiClient(ip="198.51.100.140")).status_code == 200
    slowed = _sign_in(ApiClient(ip="198.51.100.141"))
    assert (slowed.status_code, error_code(slowed)) == (429, "password_sign_in_slowed")
    # Nobody is locked out: another network has its own try...
    assert _sign_in(ApiClient(ip="192.0.2.140")).status_code == 200
    # ...and the owner's own browser is never slowed.
    for _ in range(3):
        assert _sign_in(owner).status_code == 200


def test_a_valid_recovery_code_works_whatever_the_lock(bazaar: Bazaar, db: DbSession) -> None:
    _, order = _buyer_with_an_order(bazaar, ip="203.0.113.90")
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    # The address, its network and the account are all held back...
    for _ in range(5):
        _sign_in(ApiClient(ip="198.51.100.50"), password=WRONG)
    for i in range(10):
        _sign_in(ApiClient(ip=f"198.51.100.{60 + i}"), password=WRONG)
    for i in range(10):
        _sign_in(ApiClient(ip=f"10.{i}.1.1"), password=WRONG)
    for _ in range(5):
        _recover(ApiClient(ip="198.51.100.50"), "1" * 16)
    held = _sign_in(ApiClient(ip="198.51.100.50"))
    assert (held.status_code, error_code(held)) == (429, "password_sign_in_paused")
    # ...yet the genuine code works from that very address.
    assert _recover(ApiClient(ip="198.51.100.50"), code).status_code == 200


def test_strangers_wrong_passwords_never_stop_the_owner_changing_their_password(
    db: DbSession,
) -> None:
    owner = _registered()
    for i in range(20):
        _sign_in(ApiClient(ip=f"10.{i}.2.1"), password=WRONG)
    changed = owner.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert changed.status_code == 200, changed.text
    # Wrong current passwords pause that session only (PROVISIONAL P-119-2).
    for _ in range(5):
        wrong = owner.post(
            "/me/password", json={"current_password": WRONG, "new_password": PASSWORD}
        )
        assert error_code(wrong) == "current_password_wrong"
    paused = owner.post(
        "/me/password", json={"current_password": NEW_PASSWORD, "new_password": PASSWORD}
    )
    assert (paused.status_code, error_code(paused)) == (429, "current_password_paused")
    assert _sign_in(ApiClient(ip="192.0.2.141"), password=NEW_PASSWORD).status_code == 200


def test_the_browser_cookie_is_private_proves_nothing_and_is_forgotten_after_a_year(
    db: DbSession,
) -> None:
    client = ApiClient()
    response = _register(client)
    cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith("markx_browser=")
    )
    assert "HttpOnly" in cookie
    # Bound to exactly this address (D-197): a browser takes such a cookie for all of it, or not at all.
    assert "Path=/;" in cookie
    assert "Domain" not in cookie
    assert "SameSite=lax" in cookie
    token = client.http.cookies.get("markx_browser")
    assert token
    # MarkX keeps a keyed hash of it, never the token.
    row = db.scalar(select(KnownBrowser))
    assert row is not None
    assert len(bytes(row.browser_hash)) == 32
    assert token.encode() not in bytes(row.browser_hash)
    # It signs nobody in by itself.
    alone = ApiClient()
    alone.http.cookies.set("markx_browser", token)
    assert alone.get("/me").status_code == 401
    # A refused sign-in gets no cookie.
    refused = _sign_in(ApiClient(ip="198.51.100.200"), password=WRONG)
    assert "markx_browser" not in refused.headers.get("set-cookie", "")
    # Forgotten a year after its last sign-in (PROVISIONAL P-119-15).
    db.execute(
        update(KnownBrowser).values(last_signed_in_at=datetime.now(UTC) - timedelta(days=366))
    )
    db.commit()
    assert retention.prune(db, datetime.now(UTC)) == 1
    db.commit()
    assert db.scalar(select(KnownBrowser)) is None
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "retention.prune"))
    assert entry is not None
    assert entry.after is not None
    assert entry.after["known_browsers"] == 1


# == D1 for SMS codes, so SMS is safe if it is ever switched on ===============================


def _ask(client: ApiClient, phone: str = SMS_PHONE) -> Any:
    return client.post("/auth/otp/request", json={"phone": phone})


def _enter(client: ApiClient, code: str, phone: str = SMS_PHONE) -> Any:
    return client.post("/auth/otp/verify", json={"phone": phone, "code": code})


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def test_an_sms_code_works_only_in_the_browser_that_asked_for_it() -> None:
    owner = ApiClient(ip="203.0.113.120")
    assert _ask(owner).status_code == 200
    code = latest_code(SMS_PHONE)
    another_browser = ApiClient(ip="203.0.113.120")
    assert error_code(_enter(another_browser, code)) == "otp_expired"
    assert _enter(owner, code).status_code == 200


def test_strangers_wrong_codes_never_lock_the_owner_out() -> None:
    owner = ApiClient(ip="192.0.2.120")
    owner.sign_in(SMS_PHONE)  # this browser is now known to the account
    # A stranger asks for a code for the number and guesses five times.
    stranger = ApiClient(ip="198.51.100.120")
    let_resend_cooldown_pass(SMS_PHONE)
    assert _ask(stranger).status_code == 200
    guessed = _wrong(latest_code(SMS_PHONE))
    for left in (4, 3, 2, 1):
        assert _enter(stranger, guessed).json()["error"]["details"]["attempts_left"] == left
    fifth = _enter(stranger, guessed)
    assert (fifth.status_code, error_code(fifth)) == (429, "otp_locked")
    # The stranger's place is locked for that number...
    let_resend_cooldown_pass(SMS_PHONE)
    assert error_code(_ask(stranger)) == "otp_locked"
    # ...never the owner's browser, even at that very address...
    cafe = ApiClient(ip="198.51.100.120")
    owners_browser = owner.http.cookies.get("markx_browser")
    assert owners_browser
    cafe.http.cookies.set("markx_browser", owners_browser)
    assert _ask(cafe).status_code == 200
    assert _enter(cafe, latest_code(SMS_PHONE)).status_code == 200
    # ...and never anyone at another network.
    let_resend_cooldown_pass(SMS_PHONE)
    new_phone = ApiClient(ip="10.30.0.1")
    assert _ask(new_phone).status_code == 200
    assert _enter(new_phone, latest_code(SMS_PHONE)).status_code == 200


def test_a_strangers_request_never_cancels_the_owners_code() -> None:
    owner = ApiClient(ip="192.0.2.130")
    assert _ask(owner).status_code == 200
    code = latest_code(SMS_PHONE)
    let_resend_cooldown_pass(SMS_PHONE)
    assert _ask(ApiClient(ip="198.51.100.130")).status_code == 200
    assert _enter(owner, code).status_code == 200


def test_wrong_codes_from_one_network_lock_that_network_for_that_number() -> None:
    for i in range(2):
        stranger = ApiClient(ip=f"198.51.100.{160 + i}")
        let_resend_cooldown_pass(SMS_PHONE)
        assert _ask(stranger).status_code == 200
        guessed = _wrong(latest_code(SMS_PHONE))
        for _ in range(4):
            assert error_code(_enter(stranger, guessed)) == "otp_invalid"
    third = ApiClient(ip="198.51.100.170")
    let_resend_cooldown_pass(SMS_PHONE)
    assert _ask(third).status_code == 200
    guessed = _wrong(latest_code(SMS_PHONE))
    assert error_code(_enter(third, guessed)) == "otp_invalid"
    # The tenth wrong code from the network (PROVISIONAL P-119-16) locks it.
    assert error_code(_enter(third, guessed)) == "otp_locked"
    let_resend_cooldown_pass(SMS_PHONE)
    assert error_code(_ask(ApiClient(ip="198.51.100.171"))) == "otp_locked"
    let_resend_cooldown_pass(SMS_PHONE)
    elsewhere = ApiClient(ip="192.0.2.170")
    assert _ask(elsewhere).status_code == 200
    assert _enter(elsewhere, latest_code(SMS_PHONE)).status_code == 200


def test_many_wrong_codes_for_one_number_slow_new_browsers_never_the_owners(
    db: DbSession,
) -> None:
    _set(db, "auth.otp_failures_per_number_per_hour", 3)  # PROVISIONAL P-119-17
    _set(db, "auth.sign_in_slow_seconds", 3600)
    owner = ApiClient(ip="192.0.2.180")
    owner.sign_in(SMS_PHONE)
    for i in range(3):
        stranger = ApiClient(ip=f"10.{i}.3.1")
        let_resend_cooldown_pass(SMS_PHONE)
        assert _ask(stranger).status_code == 200
        assert error_code(_enter(stranger, _wrong(latest_code(SMS_PHONE)))) == "otp_invalid"
    # A browser new to the account: one try from its network, then it waits.
    newcomer = ApiClient(ip="198.51.100.180")
    let_resend_cooldown_pass(SMS_PHONE)
    assert _ask(newcomer).status_code == 200
    code = latest_code(SMS_PHONE)
    assert error_code(_enter(newcomer, _wrong(code))) == "otp_invalid"
    slowed = _enter(newcomer, code)
    assert (slowed.status_code, error_code(slowed)) == (429, "otp_slowed")
    # The owner's own browser is never slowed.
    assert _ask(owner).status_code == 200
    assert _enter(owner, latest_code(SMS_PHONE)).status_code == 200


def test_strangers_asking_for_codes_never_use_up_the_owners_allowance(db: DbSession) -> None:
    owner = ApiClient(ip="192.0.2.190")
    owner.sign_in(SMS_PHONE)
    per_hour = settings_store.get_int(db, "auth.otp_per_phone_per_hour")
    stranger = ApiClient(ip="198.51.100.190")
    for _ in range(per_hour - 1):  # the owner's own first code counted too
        let_resend_cooldown_pass(SMS_PHONE)
        assert _ask(stranger).status_code == 200
    let_resend_cooldown_pass(SMS_PHONE)
    assert error_code(_ask(stranger)) == "rate_limited"
    assert error_code(_ask(ApiClient(ip="10.40.0.1"))) == "rate_limited"
    # The number's hour is used up for everyone else, never for the owner's
    # browser, which also never waits for a code someone else asked for.
    assert _ask(owner).status_code == 200
    assert _enter(owner, latest_code(SMS_PHONE)).status_code == 200


# == D2: staff recovery reaches only the account's owner =======================================


def test_the_tool_never_shows_a_phone_number_and_never_the_answers(
    bazaar: Bazaar, db: DbSession
) -> None:
    # An account that signed in with an SMS code, added an email address and
    # bought a phone: it has a number, and no Telegram.
    person = ApiClient(ip="203.0.113.180")
    person.sign_in("0911667701")
    assert person.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    order = _buy(bazaar, person)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    looked_up = _lookup(support)
    assert looked_up.status_code == 200, looked_up.text
    assert "phone_masked" not in looked_up.json()
    for shown in ("+251", "0911667701", "••••", order["code"], "Galaxy", "ጋላክሲ"):
        assert shown not in looked_up.text, shown
    assert looked_up.json()["refusal"] is None
    # Without the details, no code: the answer says what to ask the person.
    missing = _code_for(support, looked_up.json()["user_id"])
    assert (missing.status_code, error_code(missing)) == (422, "recovery_check_required")
    message = missing.json()["error"]["message"]
    for asked in ("code of one of their orders", "one item", "day"):
        assert asked in message


def test_staff_make_a_code_only_after_checking_details_of_the_accounts_own_orders(
    bazaar: Bazaar, db: DbSession
) -> None:
    _, order = _buyer_with_an_order(bazaar)
    _, others = _buyer_with_an_order(bazaar, "other@example.com", "203.0.113.11")
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    user_id = _lookup(support).json()["user_id"]
    placed_on = datetime.fromisoformat(order["created_at"]).astimezone(ADDIS_ABABA).date()
    wrongs = [
        _check(others),  # someone else's order
        _check(order, item="iPhone 15"),  # not in the order
        _check(order, item="Sam"),  # a piece of a word only
        _check(order, ordered_on=(placed_on - timedelta(days=2)).isoformat()),  # another day
        {**_check(order), "order_code": "MX000000"},  # no such order
    ]
    answers = []
    for wrong in wrongs:
        refused = _code_for(support, user_id, wrong)
        assert (refused.status_code, error_code(refused)) == (409, "recovery_details_wrong")
        answers.append(_answer(refused))
    # Which detail was wrong is never said.
    assert all(answer == answers[0] for answer in answers)
    assert db.scalar(select(AccountRecoveryCode)) is None
    # Each wrong check is logged, naming no detail, and staff see the count.
    failed = db.scalars(
        select(AuditLog).where(AuditLog.action == "account.recovery_check_failed")
    ).all()
    assert len(failed) == len(wrongs)
    assert {(entry.actor_user_id, entry.after) for entry in failed} == {
        (uuid.UUID(_staff_id(support)), None)
    }
    assert _lookup(support).json()["wrong_checks"] == len(wrongs)
    # The person's own words in either language, the day told a day out at
    # most (PROVISIONAL P-119-22): a code.
    day_before = (placed_on - timedelta(days=1)).isoformat()
    made = _code_for(support, user_id, _check(order, item="ጋላክሲ", ordered_on=day_before))
    assert made.status_code == 201, made.text
    db.rollback()
    row = db.scalar(select(AccountRecoveryCode))
    assert row is not None
    assert str(row.checked_order_id) == order["id"]


def test_an_account_without_orders_cannot_be_recovered_by_staff(db: DbSession) -> None:
    _registered()
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    found = _lookup(support).json()
    assert found["refusal"] == "recovery_no_history"
    guessed = {"order_code": "MX7K3F9Q", "item": "Galaxy", "ordered_on": date.today().isoformat()}
    refused = _code_for(support, found["user_id"], guessed)
    assert (refused.status_code, error_code(refused)) == (409, "recovery_no_history")
    assert db.scalar(select(AccountRecoveryCode)) is None


def test_a_staff_code_works_only_after_48_hours_and_the_account_shows_a_warning(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    assert owner.get("/me").json()["recovery_pending"] is None
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    made = _code_for(support, _lookup(support).json()["user_id"], _check(order))
    assert made.status_code == 201, made.text
    approved = bazaar.staff.post(
        f"/admin/accounts/recovery-codes/{_waiting_code_id(bazaar.staff)}/approve"
    )
    assert approved.status_code == 200, approved.text
    # The owner's open session shows the warning, with when the code works.
    pending = owner.get("/me").json()["recovery_pending"]
    assert pending is not None
    usable_from = datetime.fromisoformat(pending["usable_from"])
    assert usable_from == datetime.fromisoformat(made.json()["usable_from"])
    waits = usable_from - datetime.now(UTC)
    assert timedelta(hours=47, minutes=59) < waits <= timedelta(hours=48)  # P-119-19
    assert "auth.recovery_code_issued" in _told(db)
    # During the wait the code does not work, and the answer is the usual one.
    early = _recover(ApiClient(ip="198.51.100.150"), made.json()["code"])
    assert (early.status_code, error_code(early)) == (400, "recovery_code_invalid")
    _let_the_wait_pass(db)
    assert _recover(ApiClient(ip="198.51.100.151"), made.json()["code"]).status_code == 200


@pytest.mark.parametrize("way", ["password", "sms", "telegram"])
@pytest.mark.usefixtures("telegram_linking")
def test_the_owner_signing_in_cancels_the_request(bazaar: Bazaar, db: DbSession, way: str) -> None:
    # An account with a number (an SMS code), an email address, an order, and
    # no Telegram: staff may help it.
    person = ApiClient(ip="203.0.113.181")
    person.sign_in(SMS_PHONE)
    assert person.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    order = _buy(bazaar, person)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    # The owner signs in after all, in one of the ways.
    returning = ApiClient(ip="192.0.2.181")
    if way == "password":
        assert _sign_in(returning).status_code == 200
    elif way == "sms":
        returning.sign_in(SMS_PHONE)
    else:
        tg.sign_in(returning, A_TG, SMS_PHONE_FROM_TELEGRAM)
    assert returning.get("/me").json()["recovery_pending"] is None
    refused = _recover(ApiClient(ip="198.51.100.181"), code)
    assert (refused.status_code, error_code(refused)) == (400, "recovery_code_invalid")
    db.rollback()
    row = db.scalar(select(AccountRecoveryCode))
    assert row is not None
    assert row.revoked_reason == "owner_signed_in"
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "account.recovery_cancelled"))
    assert entry is not None
    assert entry.after is not None
    assert entry.after["reason"] == "owner_signed_in"
    assert "auth.recovery_cancelled" in _told(db)


def test_the_owner_can_cancel_the_request(bazaar: Bazaar, db: DbSession) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    made = _code_for(support, _lookup(support).json()["user_id"], _check(order))
    assert made.status_code == 201, made.text
    code_id = _waiting_code_id(bazaar.staff)
    cancelled = owner.post("/me/recovery/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["recovery_pending"] is None
    late = bazaar.staff.post(f"/admin/accounts/recovery-codes/{code_id}/approve")
    assert (late.status_code, error_code(late)) == (404, "recovery_request_not_found")
    _let_the_wait_pass(db)
    refused = _recover(ApiClient(ip="198.51.100.152"), made.json()["code"])
    assert error_code(refused) == "recovery_code_invalid"
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "account.recovery_cancelled"))
    assert entry is not None
    assert entry.after is not None
    assert entry.after["reason"] == "owner_cancelled"
    assert entry.actor_user_id == _user(db).id
    # Nothing to cancel: nothing happens.
    assert owner.post("/me/recovery/cancel").status_code == 200


def test_a_staff_code_never_signs_in_without_a_new_password(bazaar: Bazaar, db: DbSession) -> None:
    _, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    person = ApiClient(ip="198.51.100.153")
    bare = person.post("/auth/email/recover", json={"email": EMAIL, "code": code})
    assert bare.status_code == 422
    weak = person.post(
        "/auth/email/recover", json={"email": EMAIL, "code": code, "new_password": "1234567890"}
    )
    assert weak.status_code == 422
    assert person.get("/me").status_code == 401
    # The code still works with a real new password, which replaces the old.
    assert _recover(person, code).status_code == 200
    assert _sign_in(ApiClient(ip="198.51.100.154")).status_code == 401
    assert _sign_in(ApiClient(ip="198.51.100.155"), password=NEW_PASSWORD).status_code == 200


@pytest.mark.usefixtures("telegram_linking")
def test_after_a_staff_code_telegram_waits_seven_days_whichever_way_it_comes(
    bazaar: Bazaar, db: DbSession
) -> None:
    # An account with a number but no Telegram ever: by the founder's rule
    # (D-101, section 2) the first Telegram account with its number may
    # claim it. Right after a staff code, not even that.
    person = ApiClient(ip="203.0.113.182")
    person.sign_in(SMS_PHONE)
    assert person.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    order = _buy(bazaar, person)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    taker = ApiClient(ip="198.51.100.182")
    assert _recover(taker, code).status_code == 200
    browser = ApiClient(ip="198.51.100.183")
    tg.open_link(tg.start(browser), STRANGER_TG)
    shared = tg.share_phone(STRANGER_TG, SMS_PHONE_FROM_TELEGRAM)
    state = tg.type_code(browser, shared).json()
    assert (state["state"], state["reason"]) == ("refused", "recently_recovered")
    db.rollback()
    assert _user(db).bound_telegram_id is None
    # Seven days later (PROVISIONAL P-119-20) the account may connect one again.
    db.execute(
        update(AccountRecoveryCode)
        .where(AccountRecoveryCode.used_at.is_not(None))
        .values(used_at=datetime.now(UTC) - timedelta(days=7, minutes=1))
    )
    db.commit()
    assert taker.get("/me").json()["telegram_connect_blocked_until"] is None
    assert taker.post("/me/telegram/link").status_code == 201


def test_every_step_is_logged_with_the_member_of_staff_who_took_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    user_id = _lookup(support).json()["user_id"]
    assert _code_for(support, user_id, _check(order, item="iPhone")).status_code == 409
    assert _code_for(support, user_id, _check(order)).status_code == 201
    first = _waiting_code_id(bazaar.staff)
    assert bazaar.staff.post(f"/admin/accounts/recovery-codes/{first}/reject").status_code == 200
    assert _code_for(support, user_id, _check(order)).status_code == 201
    second = _waiting_code_id(bazaar.staff)
    assert bazaar.staff.post(f"/admin/accounts/recovery-codes/{second}/approve").status_code == 200
    db.rollback()
    entries = db.scalars(
        select(AuditLog).where(AuditLog.action.like("account.recovery%")).order_by(AuditLog.id)
    ).all()
    support_id, admin_id = uuid.UUID(_staff_id(support)), uuid.UUID(_staff_id(bazaar.staff))
    assert [(e.action, e.actor_user_id) for e in entries] == [
        ("account.recovery_lookup", support_id),
        ("account.recovery_check_failed", support_id),
        ("account.recovery_code_issued", support_id),
        ("account.recovery_code_rejected", admin_id),
        ("account.recovery_code_issued", support_id),
        ("account.recovery_code_approved", admin_id),
    ]
    assert {e.target_id for e in entries} == {user_id}
    issued = [e for e in entries if e.action == "account.recovery_code_issued"]
    assert all(e.after is not None and e.after["checked_order"] == order["code"] for e in issued)
    assert "auth.recovery_cancelled" in _told(db)  # the rejection was told to the person
    assert owner.get("/me").json()["recovery_pending"] is not None


def test_a_second_member_of_staff_must_approve_when_there_is_one(
    bazaar: Bazaar, db: DbSession
) -> None:
    _, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    made = _code_for(support, _lookup(support).json()["user_id"], _check(order))
    assert made.status_code == 201, made.text
    assert made.json()["needs_approval"] is True  # the bazaar's administrator could help
    waiting = support.get("/admin/accounts/recovery-codes").json()
    assert [(w["issued_by_you"], w["email"]) for w in waiting] == [(True, EMAIL)]
    code_id = waiting[0]["code_id"]
    own = support.post(f"/admin/accounts/recovery-codes/{code_id}/approve")
    assert (own.status_code, error_code(own)) == (403, "recovery_approval_by_someone_else")
    _let_the_wait_pass(db)
    # Not approved: it does not work, even after the wait.
    assert error_code(_recover(ApiClient(ip="198.51.100.156"), made.json()["code"])) == (
        "recovery_code_invalid"
    )
    approved = bazaar.staff.post(f"/admin/accounts/recovery-codes/{code_id}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["approved"] is True
    twice = bazaar.staff.post(f"/admin/accounts/recovery-codes/{code_id}/approve")
    assert (twice.status_code, error_code(twice)) == (409, "recovery_not_waiting_for_approval")
    assert _recover(ApiClient(ip="198.51.100.157"), made.json()["code"]).status_code == 200


def test_a_code_staff_reject_never_works(bazaar: Bazaar, db: DbSession) -> None:
    _, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    made = _code_for(support, _lookup(support).json()["user_id"], _check(order))
    rejected = bazaar.staff.post(
        f"/admin/accounts/recovery-codes/{_waiting_code_id(bazaar.staff)}/reject"
    )
    assert rejected.status_code == 200, rejected.text
    _let_the_wait_pass(db)
    assert error_code(_recover(ApiClient(), made.json()["code"])) == "recovery_code_invalid"
    assert bazaar.staff.get("/admin/accounts/recovery-codes").json() == []


def test_with_no_other_member_of_staff_who_could_help_no_approval_is_needed(
    bazaar: Bazaar, db: DbSession
) -> None:
    _, order = _buyer_with_an_order(bazaar)
    # The bazaar's administrator leaves; support is alone.
    admin = db.scalar(select(User).where(User.phone == "+251" + ADMIN[1:]))
    assert admin is not None
    db.execute(update(StaffMember).where(StaffMember.user_id == admin.id).values(is_active=False))
    db.commit()
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    made = _code_for(support, _lookup(support).json()["user_id"], _check(order))
    assert made.status_code == 201, made.text
    assert made.json()["needs_approval"] is False
    _let_the_wait_pass(db)
    assert _recover(ApiClient(), made.json()["code"]).status_code == 200


def test_staff_in_the_accounts_own_shop_cannot_approve_its_code(
    bazaar: Bazaar, db: DbSession
) -> None:
    ops = staff_client(db, OPS, StaffRole.OPERATIONS)
    owner, seller_id = make_seller(ops, "0911000020")
    assert owner.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    order = _buy(bazaar, owner)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    # In the shop's team as themselves: with their own account, by a link (D-127).
    themselves = ApiClient()
    themselves.sign_in(SUPPORT)
    join_team(owner, seller_id, themselves)
    made = _code_for(ops, _lookup(ops).json()["user_id"], _check(order))
    assert made.status_code == 201, made.text
    assert made.json()["needs_approval"] is True
    code_id = _waiting_code_id(bazaar.staff)
    refused = support.post(f"/admin/accounts/recovery-codes/{code_id}/approve")
    assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest")
    assert bazaar.staff.post(f"/admin/accounts/recovery-codes/{code_id}/approve").status_code == 200


# == the settings and the database ===============================================================


def test_the_new_settings_are_provisional_in_both_languages() -> None:
    specs = settings_store.SETTINGS
    for key, number in (
        ("auth.password_failures_per_network", "P-119-13"),
        ("auth.sign_in_slow_seconds", "P-119-14"),
        ("auth.known_browser_days", "P-119-15"),
        ("auth.otp_failures_per_network", "P-119-16"),
        ("auth.otp_failures_per_number_per_hour", "P-119-17"),
        ("auth.recovery_wait_hours", "P-119-19"),
        ("auth.recovery_telegram_block_days", "P-119-20"),
    ):
        assert specs[key].description.startswith(
            f"PROVISIONAL ({number}), to be confirmed before going live:"
        ), key
        assert DESCRIPTIONS_AM[key].startswith(f"ጊዜያዊ ({number})"), key
    assert specs["auth.recovery_wait_hours"].default == 48  # the founder's value
    assert specs["auth.recovery_telegram_block_days"].default == 7  # the founder's value
    assert specs["auth.recovery_code_minutes"].default == 1440  # P-119-8, a day once usable


def test_the_database_keeps_the_recovery_rules(bazaar: Bazaar, db: DbSession) -> None:
    _, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    assert _code_for(support, _lookup(support).json()["user_id"], _check(order)).status_code == 201
    db.rollback()
    row = db.scalar(select(AccountRecoveryCode))
    assert row is not None
    now = datetime.now(UTC)
    for values, constraint in (
        (
            {"approved_by_user_id": row.issued_by_user_id, "approved_at": now},
            "ck_account_recovery_codes_approved_by_someone_else",
        ),
        ({"approved_at": now}, "ck_account_recovery_codes_approved_together"),
        ({"usable_from": row.expires_at}, "ck_account_recovery_codes_expires_after_usable"),
        ({"revoked_at": now}, "ck_account_recovery_codes_revoked_with_a_reason"),
        (
            {"revoked_at": now, "revoked_reason": "because"},
            "ck_account_recovery_codes_revoked_reason_allowed",
        ),
    ):
        with pytest.raises(IntegrityError, match=constraint):
            db.execute(
                update(AccountRecoveryCode).where(AccountRecoveryCode.id == row.id).values(**values)
            )
        db.rollback()
    db.add(KnownBrowser(user_id=row.user_id, browser_hash=b"short", last_signed_in_at=now))
    with pytest.raises(IntegrityError, match="ck_known_browsers_browser_hash_length"):
        db.flush()
    db.rollback()
