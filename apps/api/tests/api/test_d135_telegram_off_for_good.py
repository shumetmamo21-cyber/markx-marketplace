"""Taking a Telegram account off a MarkX account for good (F-24, decided by the
founder; D-135), through the real API, a mail server on this machine and a bot
that is only played.

Every test here fails on the code before D-135: there was no such request, and
the database refused to let go of a Telegram account.
"""

from __future__ import annotations

import re
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import passwords, telegram_removal
from markx.accounts.models import (
    KnownBrowser,
    StaffRole,
    TelegramRemoval,
    TelegramSignIn,
    TelegramSignInStatus,
    User,
)
from markx.audit.models import AuditLog
from markx.core.db import session_scope
from markx.notifications import delivery, sms, texts
from markx.notifications import service as notifications
from markx.notifications.models import (
    DeliveryChannel,
    DeliveryStatus,
    Notification,
    Outbox,
)
from markx.notifications.push import (
    PushErrorCode,
    PushSendError,
    PushStatus,
    read_dev_push_outbox,
)
from markx.reviews import service as reviews
from markx.worker.jobs import JOBS
from markx.worker.outbox import drain
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import (
    PASSWORD,
    TG,
    TG_PHONE,
    _buyer_with_an_order,
    _connect_telegram,
    _sign_in,
    _user,
)
from tests.api.test_d122_email_links import (
    _confirm,
    _confirmed,
    _later,
    _registered,
    _reset,
    _reset_token,
    _set,
)
from tests.api.test_d122_email_links import _token as _email_token
from tests.bazaar import B_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import join_team, make_staff, staff_client, telegram_init_data
from tests.standins.smtp import HANG_UP, SmtpStandIn

pytestmark = pytest.mark.usefixtures("telegram_linking")
OTHER_TG = 7_700_002


def _worker() -> None:
    report = drain(limit=None)
    assert (report.retried, report.failed) == (0, 0)


def _ask(client: ApiClient, password: str | None = PASSWORD) -> Any:
    return client.post("/me/telegram/removal", json={"password": password})


def _token(standin: SmtpStandIn) -> str:
    """What stands after the "#" of the link that calls it back, in both languages
    and in both parts of the last email the same."""
    link = re.compile(r"http://testserver/(am|en)/keep-telegram#([0-9a-f]{64})")
    found = {m for kind in ("plain", "html") for m in link.findall(standin.taken[-1].part(kind))}
    assert {language for language, _ in found} == {"am", "en"}
    (token,) = {token for _, token in found}
    return str(token)


def _call_back(token: str, ip: str = "198.51.100.90") -> Any:
    return ApiClient(ip=ip).post("/auth/telegram/removal/call-back", json={"token": token})


def _row(db: DbSession) -> TelegramRemoval:
    db.expire_all()
    row = db.scalar(select(TelegramRemoval).order_by(TelegramRemoval.asked_at.desc()).limit(1))
    assert row is not None
    return row


def _a_week_later(db: DbSession) -> int:
    """The seven days pass for the request, and the job runs."""
    db.rollback()
    week = timedelta(days=7, minutes=1)
    db.execute(
        update(TelegramRemoval)
        .where(TelegramRemoval.status == "waiting")
        .values(
            started_at=TelegramRemoval.started_at - week,
            cuts_at=TelegramRemoval.cuts_at - week,
        )
    )
    db.commit()
    return _cut()


def _cut() -> int:
    with session_scope() as db:
        return telegram_removal.cut_due(db, datetime.now(UTC))


def _long_since(db: DbSession, days: int = 8) -> None:
    """The address and the password have stood for some days."""
    db.rollback()
    db.execute(
        text(
            "update users set password_changed_at = password_changed_at - make_interval(days => :d), "
            "email_confirmed_at = email_confirmed_at - make_interval(days => :d)"
        ),
        {"d": days},
    )
    db.commit()


def _with_telegram(standin: SmtpStandIn) -> tuple[ApiClient, ApiClient]:
    """An owner whose address is confirmed, and somebody else's Telegram account,
    with its number, that is connected to their account and signed in to it."""
    owner = _confirmed(standin)
    _connect_telegram(owner)
    other = ApiClient(ip="198.51.100.80")
    tg.sign_in(other, TG, TG_PHONE)
    _worker()
    with session_scope() as db:
        _long_since(db)
    return owner, other


def _refused(browser: ApiClient, telegram_id: int = TG, phone: str = TG_PHONE) -> str:
    payload = tg.start(browser)
    tg.open_link(payload, telegram_id)
    answer = tg.type_code(browser, tg.share_phone(telegram_id, phone)).json()
    assert answer["state"] == "refused", answer
    return str(answer["reason"])


def _told(db: DbSession, prefix: str = "auth.telegram_rem") -> list[str]:
    db.rollback()
    return [
        one
        for one in db.scalars(
            select(Notification.template)
            .where(Notification.channel == "in_app")
            .order_by(Notification.created_at, Notification.id)
        )
        if one.startswith(prefix)
    ]


# == the owner, with a confirmed address ==========================================================


def test_signing_in_with_it_stops_at_once_and_both_sides_are_told(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, other = _with_telegram(email_on)
    assert owner.get("/me/telegram/removal").json() == {
        "has_telegram": True, "refusal": None, "not_before": None, "by_email": True, "open": None,
    }  # fmt: skip
    mails, pushes = len(email_on.taken), len(read_dev_push_outbox())
    asked = _ask(owner)
    assert asked.status_code == 201, asked.text
    state = asked.json()["open"]
    assert (state["status"], state["by_email"], state["waits_for_email"]) == ("waiting", True, True)

    # Every other sign-in has ended, this one stays.
    assert other.get("/me").status_code == 401
    assert owner.get("/me").status_code == 200
    # Not with Telegram, not in the Mini App, not with the number by SMS.
    assert _refused(ApiClient(ip="198.51.100.81")) == "telegram_being_removed"
    mini = ApiClient(ip="198.51.100.82").post(
        "/auth/telegram", json={"init_data": telegram_init_data(TG)}
    )
    assert (mini.status_code, error_code(mini)) == (409, "telegram_not_linked")
    with pytest.raises(AssertionError, match="number_does_not_sign_in"):
        ApiClient(ip="198.51.100.83").sign_in(TG_PHONE)
    # With the address and the password as ever; asked twice, it is one request.
    assert _sign_in(ApiClient(ip="198.51.100.84")).status_code == 200
    assert error_code(_ask(owner)) == "telegram_removal_open"

    # Told in MarkX, by email with the link, and in that very Telegram account.
    _worker()
    assert _told(db) == ["auth.telegram_removal_started"]
    assert [m.recipient for m in email_on.taken[mails:]] == ["abebe@example.com"]
    message = email_on.taken[-1].message
    assert "A Telegram account is being taken off" in str(message["Subject"])
    assert "Keep the Telegram account" in email_on.taken[-1].part("plain")
    _token(email_on)
    sent = read_dev_push_outbox()[pushes:]
    assert [(m["template"], m["telegram_id"]) for m in sent] == [("telegram.removal_there", TG)]
    assert owner.get("/me/telegram/removal").json()["open"]["waits_for_email"] is False


def test_the_link_in_the_email_calls_it_back_for_seven_days(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    assert _ask(owner).status_code == 201
    _worker()
    token = _token(email_on)
    wrong = _call_back("0" * 64)
    assert (wrong.status_code, error_code(wrong)) == (400, "telegram_recall_invalid")
    assert _call_back(token).status_code == 200
    assert _call_back(token).status_code == 200  # pressed twice

    # As before: the same Telegram account and number, and its messages.
    user = _user(db)
    assert (user.telegram_id, user.bound_telegram_id, user.phone) == (TG, TG, TG_PHONE)
    # Whoever asked knew the password: they are signed out like everybody.
    assert owner.get("/me").status_code == 401
    tg.sign_in(ApiClient(ip="198.51.100.85"), TG, TG_PHONE)
    row = _row(db)
    assert (row.status, row.telegram_id, row.ended_by_user_id) == ("called_back", None, None)
    assert _told(db)[-1] == "auth.telegram_removal_called_back"
    _worker()
    assert "Your Telegram account stays" in str(email_on.taken[-1].message["Subject"])
    assert _a_week_later(db) == 0
    assert _user(db).bound_telegram_id == TG


def test_after_seven_days_the_tie_is_cut_and_the_number_goes_with_it(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    _ask(owner)
    _worker()
    token = _token(email_on)
    assert _cut() == 0  # not before its time
    assert _a_week_later(db) == 1
    assert _cut() == 0
    user = _user(db)
    assert (user.telegram_id, user.bound_telegram_id, user.phone) == (None, None, None)
    row = _row(db)
    assert (row.status, row.telegram_id) == ("done", None)
    log = db.scalar(select(AuditLog).where(AuditLog.action == "telegram.removed"))
    assert log is not None
    assert log.target_id == str(user.id)
    assert str(TG) not in f"{log.before}{log.after}"
    assert TG_PHONE not in f"{log.before}{log.after}"
    assert _told(db)[-1] == "auth.telegram_removed"
    late = _call_back(token)
    assert (late.status_code, error_code(late)) == (400, "telegram_recall_invalid")

    # The owner connects their own Telegram account; the other side has an
    # account of their own, with their number, and not this one.
    assert owner.get("/me/telegram/removal").json()["has_telegram"] is False
    fresh = ApiClient(ip="198.51.100.86")
    assert _sign_in(fresh).status_code == 200
    _connect_telegram(fresh, OTHER_TG)
    assert _user(db).bound_telegram_id == OTHER_TG
    theirs = ApiClient(ip="198.51.100.87")
    assert tg.sign_in(theirs, TG, TG_PHONE)["is_new_account"] is True
    assert theirs.get("/me").json()["id"] != str(user.id)


def test_it_needs_the_password_an_address_and_no_recent_recovery(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    nobody = _confirmed(email_on, "no-telegram@example.com", ip="198.51.100.60")
    assert error_code(_ask(nobody)) == "telegram_none_to_remove"
    # Made with Telegram alone: no other way in.
    only = ApiClient(ip="198.51.100.61")
    tg.sign_in(only, OTHER_TG, "+251911223355")
    assert only.get("/me/telegram/removal").json()["refusal"] == "needs_email"
    assert error_code(_ask(only)) == "telegram_removal_needs_email"

    owner, _ = _with_telegram(email_on)
    for given, code in (
        (None, "account_password_required"),
        ("wrong one", "current_password_wrong"),
    ):
        refused = _ask(owner, given)
        assert error_code(refused) == code
    assert _user(db).telegram_id == TG
    # Whoever has just come in through the mailbox may not be the owner.
    browser = ApiClient(ip="198.51.100.62")
    assert _reset(browser, _reset_token(email_on), PASSWORD + " 2").status_code == 200
    refused = _ask(browser, PASSWORD + " 2")
    assert (refused.status_code, error_code(refused)) == (409, "telegram_removal_after_recovery")
    assert _user(db).bound_telegram_id == TG


def test_a_member_of_markx_staff_keeps_it(email_on: SmtpStandIn, db: DbSession) -> None:
    owner, _ = _with_telegram(email_on)
    assert _ask(owner).status_code == 201
    _worker()
    # Somebody makes it a staff account while it waits: nothing is cut.
    make_staff(db, TG_PHONE, StaffRole.SUPPORT)
    assert _a_week_later(db) == 0
    user = _user(db)
    assert (user.telegram_id, user.phone, _row(db).end_reason) == (TG, TG_PHONE, "staff_account")
    fresh = ApiClient(ip="198.51.100.63")
    assert _sign_in(fresh).status_code == 200
    assert fresh.get("/me/telegram/removal").json()["refusal"] == "staff_account"
    refused = _ask(fresh)
    assert (refused.status_code, error_code(refused)) == (403, "staff_account_keeps_telegram")


def test_nothing_is_cut_before_the_email_went_out_and_the_time_runs_from_then(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    email_on.answers["MAIL"] = HANG_UP
    assert _ask(owner).status_code == 201
    drain(limit=None)
    assert _a_week_later(db) == 0
    assert _refused(ApiClient(ip="198.51.100.64")) == "telegram_being_removed"
    assert owner.get("/me/telegram/removal").json()["open"]["waits_for_email"] is True
    email_on.answers.clear()
    _later(db, timedelta(hours=7))
    _worker()
    db.rollback()
    row = _row(db)
    assert row.link_sent_at is not None
    assert row.cuts_at is not None
    assert row.cuts_at >= row.link_sent_at + timedelta(days=7)
    assert _call_back(_token(email_on)).status_code == 200


def test_a_code_typed_just_before_opens_nothing_just_after(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """The right code was typed, and the browser had not collected its sign-in."""
    owner, _ = _with_telegram(email_on)
    browser = ApiClient(ip="198.51.100.65")
    payload = tg.start(browser)
    tg.open_link(payload, TG)
    shown = tg.share_phone(TG, TG_PHONE)
    assert _ask(owner).status_code == 201
    db.rollback()
    db.execute(
        update(TelegramSignIn)
        .where(TelegramSignIn.status == TelegramSignInStatus.CODE_SHOWN)
        .values(status="confirmed", confirmed_at=datetime.now(UTC), code_typed_at=datetime.now(UTC),
                user_id=_user(db).id, phone=None)
    )  # fmt: skip
    db.commit()
    assert tg.code_of(shown)
    answer = tg.check(browser).json()
    assert (answer["state"], answer["reason"]) == ("refused", "telegram_being_removed")
    assert browser.get("/me").status_code == 401


def test_while_it_waits_no_telegram_account_is_connected(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    _ask(owner)
    refused = owner.post("/me/telegram/link", json={"password": PASSWORD})
    assert (refused.status_code, error_code(refused)) == (409, "telegram_removal_waits")
    for telegram_id in (TG, OTHER_TG):
        refused = owner.post("/me/telegram", json={"init_data": telegram_init_data(telegram_id)})
        assert refused.status_code == 409, refused.text
    assert _user(db).telegram_id is None
    # The browsers that had signed in with it are strangers again.
    db.rollback()
    assert max(db.scalars(select(KnownBrowser.last_signed_in_at)).all()).year == 1970


# == without a confirmed address: two members of staff ============================================


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _logged(db: DbSession, kind: str, target: str | None = None, action: str | None = None) -> int:
    db.rollback()
    rows = select(func.count()).select_from(AuditLog).where(AuditLog.target_type == kind)
    if target is not None:
        rows = rows.where(AuditLog.target_id == target)
    if action is not None:
        rows = rows.where(AuditLog.action == action)
    return db.scalar(rows) or 0


def _check(removal: str, staff: ApiClient, order: dict[str, Any], **other: Any) -> Any:
    said = {"order_code": order["code"], "item": "Galaxy A16", "ordered_on": str(date.today())}
    return staff.post(f"/admin/telegram-removals/{removal}/check", json=said | other)


def test_without_a_confirmed_address_two_members_of_staff_agree_first(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    _connect_telegram(owner)
    _long_since(db)
    other = ApiClient(ip="198.51.100.70")
    tg.sign_in(other, TG, TG_PHONE)
    drain(limit=None)
    assert _ask(owner).json()["open"] == {
        "status": "waiting_for_staff", "asked_at": _row(db).asked_at.isoformat().replace("+00:00", "Z"),
        "cuts_at": None, "by_email": False, "waits_for_email": False,
    }  # fmt: skip
    # Nothing has changed yet, and the owner is told, also in Telegram.
    assert other.get("/me").status_code == 200
    drain(limit=None)
    assert _told(db) == ["auth.telegram_removal_asked"]
    assert read_dev_push_outbox()[-1]["template"] == "auth.telegram_removal_asked"
    first = staff_client(db, "0911000301", StaffRole.SUPPORT)
    second = staff_client(db, "0911000302", StaffRole.OPERATIONS)
    (seen,) = first.get("/admin/telegram-removals").json()
    assert (seen["status"], seen["email"], seen["phone_end"], seen["checked_by"]) == (
        "waiting_for_staff", "abebe@example.com", TG_PHONE[-4:], None,
    )  # fmt: skip
    assert _logged(db, "telegram_removal", seen["id"]) == 1  # who looked at it
    path = f"/admin/telegram-removals/{seen['id']}"
    assert error_code(second.post(f"{path}/approve")) == "telegram_removal_unchecked"
    wrong = _check(seen["id"], first, order, item="Washing machine")
    assert (wrong.status_code, error_code(wrong)) == (409, "recovery_details_wrong")
    assert _logged(db, "user", action="account.recovery_check_failed") == 1
    assert _check(seen["id"], first, order).status_code == 200
    alone = first.post(f"{path}/approve")
    assert (alone.status_code, error_code(alone)) == (403, "telegram_removal_by_someone_else")
    assert other.get("/me").status_code == 200
    assert second.post(f"{path}/approve").status_code == 200
    # From here on as for everybody, without an email.
    assert other.get("/me").status_code == 401
    assert owner.get("/me").status_code == 200
    drain(limit=None)
    assert read_dev_push_outbox()[-1]["template"] == "telegram.removal_there"
    assert _a_week_later(db) == 1
    assert _user(db).bound_telegram_id is None
    for role in (StaffRole.FINANCE, StaffRole.CATALOGUE):
        outsider = staff_client(db, f"091100031{role.value[0] == 'f':d}", role)
        assert outsider.get("/admin/telegram-removals").status_code == 403


def test_staff_can_refuse_it_or_call_it_back_and_never_their_own(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    _connect_telegram(owner)
    _long_since(db)
    _ask(owner)
    first = staff_client(db, "0911000303", StaffRole.SUPPORT)
    second = staff_client(db, "0911000304", StaffRole.SUPPORT)
    removal = first.get("/admin/telegram-removals").json()[0]["id"]
    path = f"/admin/telegram-removals/{removal}"
    assert first.post(f"{path}/stop", json={"reason": "Not the owner"}).status_code == 200
    assert (_row(db).status, _told(db)) == (
        "refused",
        ["auth.telegram_removal_asked", "auth.telegram_removal_refused"],
    )
    assert _user(db).telegram_id == TG
    # Asked again, agreed to, and then called back for somebody on the phone.
    _ask(owner)
    removal = first.get("/admin/telegram-removals").json()[0]["id"]
    path = f"/admin/telegram-removals/{removal}"
    assert _check(removal, first, order).status_code == 200
    assert second.post(f"{path}/approve").status_code == 200
    assert _user(db).telegram_id is None
    assert first.post(f"{path}/stop", json={"reason": "The owner called us"}).status_code == 200
    row = _row(db)
    assert (row.status, row.end_reason) == ("called_back", "The owner called us")
    assert _user(db).telegram_id == TG
    assert error_code(first.post(f"{path}/stop", json={"reason": "Once more"})) == (
        "telegram_removal_not_waiting"
    )


# == what the independent review found ==============================================================


def test_somebody_with_the_phone_for_ten_minutes_cannot_keep_the_owner_out(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """An account made with Telegram alone; somebody adds an address of their own."""
    tg.sign_in(ApiClient(ip="198.51.100.40"), TG, TG_PHONE)
    guest = ApiClient(ip="198.51.100.41")
    tg.sign_in(guest, TG, TG_PHONE)
    added = guest.post("/me/email", json={"email": "somebody@example.com", "password": PASSWORD})
    assert added.status_code in (200, 201), added.text
    _worker()
    # By staff or, once the address is confirmed, by email: it has to wait.
    for confirm in (False, True):
        if confirm:
            assert _confirm(guest, _email_token(email_on, "confirm-email")).status_code == 200
        state = guest.get("/me/telegram/removal").json()
        assert state["by_email"] is confirm
        assert state["not_before"] is not None
        refused = _ask(guest)
        assert (refused.status_code, error_code(refused)) == (
            409,
            "telegram_removal_after_recovery",
        )
        assert "until" in refused.json()["error"]["details"]
    # A password chosen again without the old one, after a sign-in with Telegram,
    # begins the days anew; so does an address confirmed only now.
    for column in ("password_changed_at", "email_confirmed_at"):
        _long_since(db)
        db.execute(text(f"update users set {column} = now() - interval '6 days'"))
        db.commit()
        assert error_code(_ask(guest)) == "telegram_removal_after_recovery"
    assert db.scalar(select(func.count()).select_from(TelegramRemoval)) == 0
    tg.sign_in(ApiClient(ip="198.51.100.42"), TG, TG_PHONE)
    _long_since(db)
    assert _ask(guest).status_code == 201


def test_a_mini_app_that_signs_in_at_that_moment_does_not_stay(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _with_telegram(email_on)
    user_id = _user(db).id
    db.rollback()
    answers: list[Any] = []
    mini = ApiClient(ip="198.51.100.43")
    with session_scope() as holding:
        passwords._lock_user(holding, user_id)
        signing_in = threading.Thread(
            target=lambda: answers.append(
                mini.post("/auth/telegram", json={"init_data": telegram_init_data(TG)})
            )
        )
        signing_in.start()
        signing_in.join(1.5)
        assert not answers, "it did not wait for the account's row"
        holding.execute(
            text("update users set telegram_id = null, telegram_linked_at = null where id = :u"),
            {"u": user_id},
        )
    signing_in.join(30)
    assert (answers[0].status_code, error_code(answers[0])) == (409, "telegram_not_linked")


def _withdraw(client: ApiClient, password: str | None) -> Any:
    return client.post("/me/telegram/removal/withdraw", json={"password": password})


def test_a_request_for_staff_ends_with_the_password_and_after_thirty_days(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    _connect_telegram(owner)
    staff = staff_client(db, "0911000305", StaffRole.SUPPORT)
    _long_since(db, 9)
    assert _ask(owner).status_code == 201
    removal = str(staff.get("/admin/telegram-removals").json()[0]["id"])
    # The owner shuts out whoever knew the password: staff cannot go on.
    changed = owner.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": PASSWORD + " 3"}
    )
    assert changed.status_code == 200, changed.text
    assert staff.get("/admin/telegram-removals").json() == []
    assert error_code(_check(removal, staff, order)) == "telegram_removal_not_waiting"
    assert (_row(db).status, _row(db).end_reason) == ("refused", "new_password")
    # Taken back with the password, and nothing to take back twice.
    _long_since(db, 9)
    assert _ask(owner, PASSWORD + " 3").status_code == 201
    assert error_code(_withdraw(owner, None)) == "account_password_required"
    assert error_code(_withdraw(owner, PASSWORD)) == "current_password_wrong"
    back = _withdraw(owner, PASSWORD + " 3")
    assert (back.status_code, back.json()["open"]) == (200, None)
    assert _row(db).end_reason == "withdrawn"
    assert error_code(_withdraw(owner, PASSWORD + " 3")) == "telegram_removal_not_waiting"
    # Nobody answered.
    assert _ask(owner, PASSWORD + " 3").status_code == 201
    for days, waits in ((29, 1), (2, 0)):
        db.rollback()
        db.execute(update(TelegramRemoval).where(TelegramRemoval.status == "waiting_for_staff")
                   .values(asked_at=TelegramRemoval.asked_at - timedelta(days=days)))  # fmt: skip
        db.commit()
        assert _cut() == 0
        assert len(staff.get("/admin/telegram-removals").json()) == waits
    assert _user(db).telegram_id == TG
    # Written down, and the owner is told, each of the three times.
    assert _logged(db, "user", action="telegram.removal_ended") == 3
    assert _told(db).count("auth.telegram_removal_ended") == 3


def test_whoever_has_the_telegram_account_cannot_end_the_request_for_staff(
    bazaar: Bazaar, db: DbSession
) -> None:
    """They are still signed in while it waits: nothing that needs only that ends it."""
    owner, order = _buyer_with_an_order(bazaar)
    _connect_telegram(owner)
    _long_since(db)
    assert _ask(owner).status_code == 201
    other = ApiClient(ip="198.51.100.48")
    tg.sign_in(other, TG, TG_PHONE)
    assert error_code(_withdraw(other, "a guess")) == "current_password_wrong"
    assert other.post("/auth/sign-out-everywhere").status_code in (200, 204)
    other = ApiClient(ip="198.51.100.49")
    tg.sign_in(other, TG, TG_PHONE)
    # "Forgot password" with Telegram: no old password is asked.
    chosen = other.post("/me/password", json={"new_password": PASSWORD + " 5"})
    assert chosen.status_code == 200, chosen.text
    assert error_code(_withdraw(other, PASSWORD + " 5")) == "telegram_removal_after_recovery"
    assert _row(db).status == "waiting_for_staff"
    first = staff_client(db, "0911000312", StaffRole.SUPPORT)
    second = staff_client(db, "0911000313", StaffRole.SUPPORT)
    (seen,) = first.get("/admin/telegram-removals").json()
    assert seen["password_is_newer"] is True
    assert _check(seen["id"], first, order).status_code == 200
    assert second.post(f"/admin/telegram-removals/{seen['id']}/approve").status_code == 200
    assert other.get("/me").status_code == 401
    # Nor does the message to that Telegram account say how.
    for language in ("en", "am"):
        said = texts.render_telegram("auth.telegram_removal_asked", {}, language)
        assert "password" not in said
        assert "የይለፍ" not in said


def test_what_has_begun_is_called_back_only_with_the_link(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    assert _ask(owner).status_code == 201
    assert error_code(_withdraw(owner, PASSWORD)) == "telegram_removal_not_waiting"
    changed = owner.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": PASSWORD + " 3"}
    )
    assert changed.status_code == 200, changed.text
    assert _row(db).status == "waiting"


def test_no_sms_goes_to_a_number_that_is_being_taken_off(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the first time nor when an earlier attempt is made again."""
    owner, _ = _with_telegram(email_on)
    _set(db, "notifications.sms_enabled", True)
    _set(db, "notifications.sms_cooldown_seconds", 0)
    monkeypatch.setattr(delivery, "recipient_may_receive", lambda *_: None)

    def note() -> uuid.UUID:
        one = Notification(user_id=_user(db).id, channel="in_app", template="dispute.decided",
                           params={"order_code": "MX-A3C4D6"})  # fmt: skip
        db.add(one)
        db.commit()
        return one.id

    def sent(note_id: uuid.UUID) -> tuple[str, str | None]:
        with session_scope() as one:
            mine, user = one.get(Notification, note_id), one.get(User, _user(db).id)
            assert mine is not None
            assert user is not None
            senders = delivery.Senders(lambda: None, sms.get_sms_sender)
            delivery._sms(one, Outbox(topic="notification", payload={}), mine, user, senders)
        now = delivery._current(note_id, DeliveryChannel.SMS)
        assert now is not None
        return str(now.status), now.reason

    assert sent(note())[0] == "accepted"
    again = note()
    with session_scope() as one:
        mine = one.get(Notification, again)
        assert mine is not None
        delivery._record(
            mine, DeliveryChannel.SMS, status=DeliveryStatus.RETRYING, reason="timeout"
        )
    assert _ask(owner).status_code == 201
    for one_note in (again, note()):
        assert sent(one_note) == ("skipped", "number_being_removed")


def test_a_blocked_account_is_neither_cut_nor_forgotten(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    assert _ask(owner).status_code == 201

    def status(value: str) -> None:
        db.rollback()
        db.execute(update(User).values(status=value))
        db.commit()

    status("blocked")
    sent = len(email_on.taken)
    drain(limit=None)
    assert len(email_on.taken) == sent
    status("active")
    drain(datetime.now(UTC) + timedelta(hours=7), limit=None)
    assert len(email_on.taken) == sent + 1  # it comes once the account is not blocked any more
    status("blocked")
    assert _a_week_later(db) == 0
    assert _user(db).bound_telegram_id == TG
    status("active")
    assert _cut() == 1


def test_where_no_email_may_go_out_staff_agree_first(email_on: SmtpStandIn, db: DbSession) -> None:
    owner, _ = _with_telegram(email_on)
    _set(db, "email.daily_total", 0)
    assert owner.get("/me/telegram/removal").json()["by_email"] is False
    assert _ask(owner).json()["open"]["status"] == "waiting_for_staff"
    assert _user(db).telegram_id == TG


def _answering(real: Callable[..., Any], address: dict[str, str]) -> Callable[..., Any]:
    """The database, but for the address of an order."""
    return lambda query, *a, **k: (
        address if "address_snapshot" in str(query) else real(query, *a, **k)
    )


def test_whoever_gets_the_telegram_account_is_no_stranger_to_the_shop(
    email_on: SmtpStandIn, bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review tie of D-134 outlives the cut, by a keyed hash."""
    owner, _ = _with_telegram(email_on)
    join_team(bazaar.a, bazaar.a_id, owner)
    assert _ask(owner).status_code == 201
    drain(limit=None)
    assert _a_week_later(db) == 1
    their, stranger = ApiClient(ip="198.51.100.44"), ApiClient(ip="198.51.100.45")
    tg.sign_in(their, TG, TG_PHONE)
    tg.sign_in(stranger, OTHER_TG, "+251911223366")
    db.rollback()
    for client, tied in ((their, reviews.TEAM_PHONE), (stranger, None)):
        user = db.get(User, uuid.UUID(client.get("/me").json()["id"]))
        assert user is not None
        shop = uuid.UUID(bazaar.a_id)
        assert reviews._tie_to_the_team(db, user, shop, uuid.uuid4()) == tied
    # Nor is somebody whose order goes to that number.
    order_id = uuid.uuid4()
    monkeypatch.setattr(db, "scalar", _answering(db.scalar, {"phone": TG_PHONE}))
    assert user is not None
    assert reviews._tie_to_the_team(db, user, shop, order_id) == reviews.TEAM_PHONE


# == rules that no test held =======================================================================


def test_only_the_owner_signed_in_as_themselves_and_only_so_many_tries(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    staff = staff_client(db, "0911000306", StaffRole.SUPER_ADMIN)
    assert error_code(_ask(staff)) == "customer_session_required"
    assert error_code(_withdraw(staff, PASSWORD)) == "customer_session_required"
    for _ in range(passwords.CHANGES_PER_ACCOUNT_PER_HOUR):
        answer = _ask(owner, "wrong one")
    assert answer.status_code in (400, 429)
    assert _ask(owner).status_code == 429
    assert _user(db).telegram_id == TG


def test_wrong_links_are_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telegram_removal, "WRONG_LINKS_PER_HOUR", 2)
    assert [_call_back("0" * 64).status_code for _ in range(3)] == [400, 400, 429]


def test_when_it_begins_open_links_end_and_only_what_was_connected_comes_back(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    reset = _reset_token(email_on)
    assert owner.delete("/me/telegram").status_code in (200, 204)
    assert owner.post("/me/telegram/link", json={"password": PASSWORD}).status_code in (200, 201)
    assert _ask(owner).status_code == 201
    db.rollback()
    assert db.scalar(text("select count(*) from telegram_link_tokens "
                          "where status = 'pending'")) == 0  # fmt: skip
    late = _reset(ApiClient(ip="198.51.100.46"), reset, PASSWORD + " 4")
    assert late.status_code == 400, late.text
    _worker()
    token = _token(email_on)
    assert _call_back(token).status_code == 200
    user = _user(db)
    assert (user.telegram_id, user.bound_telegram_id) == (None, TG)  # its messages stay off


def test_a_link_answers_nothing_that_staff_have_ended_and_goes_out_once(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    assert _ask(owner).status_code == 201
    _worker()
    token, sent = _token(email_on), len(email_on.taken)
    with session_scope() as again:
        telegram_removal._leave_email(again, _row(db).id)
    _worker()
    assert len(email_on.taken) == sent
    staff = staff_client(db, "0911000307", StaffRole.SUPPORT)
    path = f"/admin/telegram-removals/{_row(db).id}"
    assert staff.post(f"{path}/stop", json={"reason": "They called us"}).status_code == 200
    assert _call_back(token).status_code == 400


def test_the_telegram_account_is_told_again_after_a_failure_and_never_after_a_call_back(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, _ = _with_telegram(email_on)
    real, broken = telegram_removal.get_push_sender, [True]

    class Down:
        def send(self, **_: Any) -> None:
            raise PushSendError(PushErrorCode.TIMEOUT, PushStatus.FAILED)

    monkeypatch.setattr(
        telegram_removal, "get_push_sender", lambda: Down() if broken[0] else real()
    )

    def told() -> int:
        return sum(m["template"] == "telegram.removal_there" for m in read_dev_push_outbox())

    assert _ask(owner).status_code == 201
    assert drain(limit=None).retried == 1
    broken[0] = False
    drain(datetime.now(UTC) + timedelta(hours=1), limit=None)
    assert told() == 1
    assert _call_back(_token(email_on)).status_code == 200
    with session_scope() as again:
        row = again.scalars(select(TelegramRemoval)).one()
        notifications.enqueue(again, telegram_removal.TOPIC_THERE, {"removal_id": str(row.id)})
    _worker()
    assert told() == 1


def test_staff_never_act_on_an_account_of_their_own_shop_nor_without_orders(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    _connect_telegram(owner)
    tg.sign_in(ApiClient(ip="198.51.100.47"), TG, TG_PHONE)  # the number comes too
    _long_since(db)
    join_team(bazaar.b, bazaar.b_id, owner)
    insider = staff_client(db, B_PHONE, StaffRole.SUPER_ADMIN)  # the shop's owner
    assert _ask(owner).status_code == 201
    removal = insider.get("/admin/telegram-removals").json()[0]["id"]
    path = f"/admin/telegram-removals/{removal}"
    for refused in (
        _check(removal, insider, order),
        insider.post(f"{path}/approve"),
        insider.post(f"{path}/stop", json={"reason": "No" * 3}),
    ):
        assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest")
    # Two others agree, but it has become a staff account meanwhile.
    first = staff_client(db, "0911000309", StaffRole.SUPPORT)
    second = staff_client(db, "0911000310", StaffRole.SUPPORT)
    assert _check(removal, first, order).status_code == 200
    make_staff(db, TG_PHONE, StaffRole.SUPPORT)
    late = second.post(f"{path}/approve")
    assert late.status_code == 409, late.text
    assert error_code(late) == "telegram_removal_not_waiting"
    assert _user(db).telegram_id == TG


def test_without_orders_staff_have_nothing_to_check(db: DbSession) -> None:
    owner = _registered()
    _connect_telegram(owner)
    _long_since(db)
    assert _ask(owner).status_code == 201
    staff = staff_client(db, "0911000311", StaffRole.SUPPORT)
    (seen,) = staff.get("/admin/telegram-removals").json()
    assert seen["has_orders"] is False
    refused = _check(seen["id"], staff, {"code": "MX-A3C4D6"})
    assert (refused.status_code, error_code(refused)) == (409, "recovery_no_history")


# == the database's own rule =======================================================================


def test_the_database_lets_go_of_a_telegram_account_only_for_a_request_whose_time_has_come(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    let_go = text("update users set telegram_id = null, telegram_linked_at = null, "
                  "bound_telegram_id = null where bound_telegram_id = :t")  # fmt: skip
    change = text("update users set telegram_id = null, telegram_linked_at = null, "
                  "bound_telegram_id = 5 where bound_telegram_id = :t")  # fmt: skip
    for prepared in (lambda: None, lambda: _ask(owner)):
        prepared()
        for statement in (let_go, change):
            db.rollback()
            with pytest.raises(IntegrityError, match="never changed"):
                db.execute(statement, {"t": TG})
    db.rollback()
    db.execute(text("update telegram_removals set started_at = started_at - interval '8 days', "
                    "cuts_at = cuts_at - interval '8 days'"))  # fmt: skip
    db.commit()
    with pytest.raises(IntegrityError, match="never changed"):
        db.execute(change, {"t": TG})
    db.rollback()
    db.execute(let_go, {"t": TG})
    db.rollback()


def test_the_link_and_the_job_at_the_same_moment_end_in_one_of_the_two(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner, _ = _with_telegram(email_on)
    _ask(owner)
    _worker()
    token = _token(email_on)
    db.rollback()
    db.execute(text("update telegram_removals set started_at = started_at - interval '8 days', "
                    "cuts_at = cuts_at - interval '8 days'"))  # fmt: skip
    db.commit()
    answers: list[Any] = []
    start = threading.Barrier(2)

    def run(act: Callable[[], Any]) -> None:
        start.wait()
        answers.append(act())

    acts: tuple[Callable[[], Any], ...] = (_cut, lambda: _call_back(token).status_code)
    both = [threading.Thread(target=run, args=(act,)) for act in acts]
    for one in both:
        one.start()
    for one in both:
        one.join(30)
    user, row = _user(db), _row(db)
    if row.status == "done":
        assert (sorted(answers), user.bound_telegram_id) == ([1, 400], None)
    else:
        assert (sorted(answers), user.bound_telegram_id) == ([0, 200], TG)


def test_the_job_runs_and_every_message_says_what_to_do_in_both_languages() -> None:
    assert any(job.name == "accounts.cut_telegram" for job in JOBS)
    for template in (
        "telegram.removal_there", "auth.telegram_removal_asked", "auth.telegram_removal_ended",
        "auth.telegram_removal_called_back",
        "auth.telegram_removal_refused",
    ):  # fmt: skip
        for language in ("en", "am"):
            said = texts.render_telegram(template, {}, language)
            assert said not in texts.GENERIC_TEXT.values()
            assert len(said) > 80
