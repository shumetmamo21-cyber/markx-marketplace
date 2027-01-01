"""A new password needs the old one, and the account's owner is told at once of
what changed about its sign-in, in MarkX, in Telegram and by email, with what
to do if it was not them (the founder's request of 23 December 2026, D-130).

Emails go to a mail server on this machine (`tests/standins/smtp.py`); a
Telegram message is a line in a file of the test. Every test here fails on the
code before D-130.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session, StaffRole, User
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.notifications import email, email_texts, security, texts
from markx.notifications.models import EmailPurpose, EmailRecord, Notification
from markx.telegram_bot import keyboards
from markx.worker.outbox import drain
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import (
    NEW_PASSWORD,
    PASSWORD,
    TG,
    TG_PHONE,
    _buyer_with_an_order,
    _connect_telegram,
    _registered,
    _sign_in,
    _usable_code,
    _user,
)
from tests.api.test_d122_email_links import _confirmed, _reset, _reset_token
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import make_staff, staff_client, telegram_init_data
from tests.standins.smtp import HANG_UP, SmtpStandIn

EMAIL = "abebe@example.com"
ETHIOPIC = re.compile(r"[\u1200-\u137f]")
FOUNDERS_LIST = (
    "auth.new_sign_in",
    "auth.telegram_connected",
    "auth.email_added",
    "auth.email_corrected",
    "auth.password_changed",
    "auth.recovery_code_issued",
)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _worker() -> None:
    report = drain(limit=None)
    assert (report.retried, report.failed) == (0, 0)


def _told(db: DbSession) -> list[str]:
    db.rollback()
    return list(
        db.scalars(
            select(Notification.template)
            .where(Notification.channel == "in_app")
            .order_by(Notification.created_at, Notification.id)
        )
    )


def _subjects(server: SmtpStandIn) -> list[str]:
    return [str(taken.message["Subject"]) for taken in server.taken]


# == 6. a new password needs the old one ===========================================================


@pytest.mark.usefixtures("telegram_linking")
def test_with_a_confirmed_address_a_telegram_sign_in_is_not_enough_for_a_new_password(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    _connect_telegram(owner)
    browser = ApiClient(ip="198.51.100.80")
    signed = tg.sign_in(browser, TG, TG_PHONE)
    assert signed["me"]["password_change_needs_current"] is True
    assert browser.get("/me").json()["password_change_needs_current"] is True
    refused = browser.post("/me/password", json={"new_password": NEW_PASSWORD})
    assert (refused.status_code, error_code(refused)) == (422, "current_password_required")
    assert _sign_in(ApiClient(ip="198.51.100.81")).status_code == 200  # still the old one
    changed = browser.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert changed.status_code == 200, changed.text


@pytest.mark.usefixtures("telegram_linking")
def test_the_way_without_the_old_password_stays_where_email_cannot_help(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The address is not confirmed; or it is, and this server sends no email."""
    owner = _registered()
    _connect_telegram(owner)
    browser = ApiClient(ip="198.51.100.82")
    signed = tg.sign_in(browser, TG, TG_PHONE)
    assert signed["me"]["password_change_needs_current"] is False
    db.execute(update(User).values(email_confirmed_at=func.now()))
    db.commit()
    assert browser.get("/me").json()["password_change_needs_current"] is True
    settings_store.set_setting(db, "email.daily_total", 0)  # no email goes out at all
    db.commit()
    assert browser.get("/me").json()["password_change_needs_current"] is False
    assert browser.post("/me/password", json={"new_password": NEW_PASSWORD}).status_code == 200


# == 8. the owner is told ==========================================================================


def test_telegram_says_what_happened_and_what_to_do_in_both_languages() -> None:
    for template in FOUNDERS_LIST:
        for language in ("en", "am"):
            said = texts.render_telegram(template, {}, language)
            assert said not in texts.GENERIC_TEXT.values(), template
            assert "{" not in said
            assert len(said) > 80
            if language == "am":
                assert len(ETHIOPIC.findall(said)) > 40
                assert "እርስዎ" in said
            else:
                assert re.search(r"\bnot\b", said), said
        # A button leads to where the person can act.
        markup = keyboards.for_notification(template, {}, "en")
        assert markup is not None
        assert markup["inline_keyboard"][0][0]["url"].endswith("/en/account?show=security")


def test_every_email_notice_names_nobody_and_says_what_to_do() -> None:
    assert set(security.EMAILED) == (
        set(FOUNDERS_LIST) - {"auth.new_sign_in"}
        # Where a shop's buyers pay it, told to its owner alike (D-132).
        | {"seller.payment_details_changed"}
        # A Telegram account taken off for good (D-135).
        | {"auth.telegram_removal_called_back", "auth.telegram_removed"}
        # The own account is deleted, or stays (D-204).
        | {"auth.deletion_asked", "auth.deletion_called_back"}
        # A Google account is connected, or taken off (D-205).
        | {"auth.google_connected", "auth.google_taken_off"}
        # A staff member's own keys (D-151).
        | {"auth.staff_password_changed", "auth.staff_authenticator_changed"}
        | {"auth.staff_authenticator_link"}
    )
    for template in security.EMAILED:
        for language in ("en", "am"):
            sent = email_texts.notice_email(
                to="a@example.com", language=language, template=template,
                contact="support@markx.example", origin="https://markx.example",
            )  # fmt: skip
            assert "If it was not you:" in sent.text
            assert "እርስዎ ካልሆኑ፦" in sent.text
            # Where the person can act: of a deletion, the page that keeps the account (D-204).
            page = (
                "delete-account" if template == "auth.deletion_asked" else "account?show=security"
            )
            assert f"https://markx.example/am/{page}" in sent.text
            assert "support@markx.example" in sent.text
            assert f"{BRAND} never asks for your password by email." in sent.text
            assert "a@example.com" not in sent.text + sent.html + sent.subject
            assert (sent.text.index("If it was not you") < sent.text.index("እርስዎ ካልሆኑ")) == (
                language == "en"
            )


@pytest.mark.usefixtures("telegram_linking")
def test_each_change_is_told_in_markx_in_telegram_and_by_email(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    before = len(email_on.taken)
    _connect_telegram(owner)
    owner.post("/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert _told(db) == ["auth.telegram_connected", "auth.password_changed"]
    from markx.notifications.push import read_dev_push_outbox

    _worker()
    assert [m["template"] for m in read_dev_push_outbox()] == [
        "auth.telegram_connected",
        "auth.password_changed",
    ]
    assert [t.recipient for t in email_on.taken[before:]] == [EMAIL, EMAIL]
    assert "Telegram was connected to your account" in _subjects(email_on)[before]
    assert "Your password was changed" in _subjects(email_on)[before + 1]
    records = db.scalars(select(EmailRecord.purpose).order_by(EmailRecord.created_at)).all()
    assert list(records)[-2:] == ["notice", "notice"]


def test_a_new_sign_in_is_told_when_the_browser_is_new_or_someone_is_signed_in(
    db: DbSession,
) -> None:
    owner = _registered()
    assert _told(db) == []  # making the account is no strange sign-in
    assert owner.post("/auth/sign-out").status_code == 200
    # The same browser again, and nobody signed in elsewhere: nothing new.
    assert _sign_in(owner).status_code == 200
    assert _told(db) == []
    assert owner.post("/auth/sign-out").status_code == 200
    # Another browser, though nobody is signed in: told (before D-130 it was not).
    assert _sign_in(ApiClient(ip="198.51.100.70")).status_code == 200
    assert _told(db) == ["auth.new_sign_in"]
    # The known browser while the other one is signed in: told, as before.
    assert _sign_in(owner).status_code == 200
    assert _told(db) == ["auth.new_sign_in"] * 2


def test_a_new_sign_in_goes_by_no_email(email_on: SmtpStandIn, db: DbSession) -> None:
    _confirmed(email_on)
    before = len(email_on.taken)
    assert _sign_in(ApiClient(ip="198.51.100.71")).status_code == 200
    assert _told(db) == ["auth.new_sign_in"]
    _worker()
    assert len(email_on.taken) == before


@pytest.mark.usefixtures("telegram_linking")
def test_notices_go_only_to_a_confirmed_address(email_on: SmtpStandIn, db: DbSession) -> None:
    owner = _registered()
    _worker()
    before = len(email_on.taken)  # the link that confirms it
    _connect_telegram(owner)
    owner.post("/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    _worker()
    assert _told(db) == ["auth.telegram_connected", "auth.password_changed"]
    assert len(email_on.taken) == before


def test_the_warning_about_a_recovery_code_goes_to_an_unconfirmed_address_too(
    email_on: SmtpStandIn, bazaar: Bazaar, db: DbSession
) -> None:
    _, order = _buyer_with_an_order(bazaar)
    db.execute(update(User).where(User.email == EMAIL).values(name="Abebe Kebede"))
    db.commit()
    _worker()
    before = len(email_on.taken)
    support = staff_client(db, "0911000320", StaffRole.SUPPORT)
    _usable_code(db, support, bazaar.staff, order)
    _worker()
    warned = email_on.taken[before:]
    assert [t.recipient for t in warned] == [EMAIL]
    words = warned[0].part("plain") + warned[0].part("html")
    assert "A recovery code was made for your account" in str(warned[0].message["Subject"])
    assert "Signing in stops the code" in words
    # Nobody has shown that this mailbox is the owner's: no name, no order.
    for private in ("Abebe Kebede", order["code"], "Samsung", "0911"):
        assert private not in words
    db.rollback()
    assert db.scalar(select(EmailRecord.purpose).order_by(EmailRecord.created_at.desc()).limit(1)) == (
        "warning"
    )  # fmt: skip


def _passwords(owner: ApiClient, times: int) -> None:
    now = PASSWORD
    for number in range(times):
        new = f"another password {number}"
        changed = owner.post("/me/password", json={"current_password": now, "new_password": new})
        assert changed.status_code == 200, changed.text
        now = new


def test_one_account_gets_five_notices_a_day_by_email_and_every_one_in_markx(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    before = len(email_on.taken)
    _passwords(owner, 7)
    _worker()
    assert len(email_on.taken) - before == email.NOTICES_PER_ACCOUNT_PER_DAY == 5
    assert _told(db).count("auth.password_changed") == 7
    # They take nothing of what the owner needs to get back in.
    user = _user(db)
    now = datetime.now(UTC)
    assert email.account_has_room(db, user.id, now, known_browser=False)
    settings_store.set_setting(db, "auth.email_per_account_per_day", 2)
    db.commit()
    # One confirmation went out; the five notices are not counted here.
    assert email.account_has_room(db, user.id, now, known_browser=False)


def test_notices_have_a_part_of_the_total_of_their_own(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    settings_store.set_setting(db, "email.daily_notices", 1)
    db.commit()
    before = len(email_on.taken)
    _passwords(owner, 2)
    _worker()
    assert len(email_on.taken) - before == 1
    now = datetime.now(UTC)
    assert not email.has_room(db, EmailPurpose.NOTICE, now)
    for purpose in (EmailPurpose.WARNING, EmailPurpose.RESET, EmailPurpose.CONFIRM):
        assert email.has_room(db, purpose, now)
    # It is tried again later, and a day after it happened no more.
    waiting = db.scalar(
        text("select count(*) from outbox where topic = 'email.notice' and status = 'pending'")
    )
    assert waiting == 1


def test_a_notice_waits_while_the_mail_server_takes_nothing(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    before = len(email_on.taken)
    email_on.password = "another-one-now"
    _passwords(owner, 1)
    _worker()
    assert len(email_on.taken) == before
    email_on.password = "abcdefghijklmnop"
    db.execute(text("update outbox set run_after = now() where status = 'pending'"))
    db.execute(
        text("update email_messages set completed_at = completed_at - interval '2 hours', "
             "created_at = created_at - interval '2 hours' where error_code is not null")
    )  # fmt: skip
    db.commit()
    _worker()
    assert len(email_on.taken) == before + 1
    _worker()
    assert len(email_on.taken) == before + 1  # once


def test_a_blocked_account_gets_no_notice(email_on: SmtpStandIn, db: DbSession) -> None:
    owner = _confirmed(email_on)
    before = len(email_on.taken)
    _passwords(owner, 1)
    db.execute(update(User).values(status="blocked"))
    db.commit()
    _worker()
    assert len(email_on.taken) == before


def test_with_email_off_nothing_waits_for_the_mail_server(db: DbSession) -> None:
    owner = _registered()
    _passwords(owner, 1)
    assert db.scalar(text("select count(*) from outbox where topic = 'email.notice'")) == 0
    assert _told(db) == ["auth.password_changed"]


def test_an_email_address_added_is_told_and_its_session_was_recent(db: DbSession) -> None:
    client = ApiClient(ip="198.51.100.73")
    client.sign_in("0911223344")
    assert client.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    assert _told(db) == ["auth.email_added"]


def test_staff_who_forgot_their_own_password_keep_the_way_through_telegram(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """PROVISIONAL (P-130-6): no link by email ever opens a staff account
    (P-119-10), so email cannot help it either."""
    from markx.accounts import passwords

    make_staff(db, "0911223344")
    db.execute(
        update(User).values(
            email=EMAIL, password_hash="x", password_changed_at=func.now(),
            email_confirmed_at=func.now(),
        )
    )  # fmt: skip
    db.commit()
    user = _user(db)
    assert passwords.needs_current_password(db, user, "telegram", None) is False
    db.execute(text("update staff_members set is_active = false"))
    db.commit()
    assert passwords.needs_current_password(db, user, "telegram", None) is True
    long_ago = datetime.now(UTC) - timedelta(minutes=31)
    db.execute(text("update staff_members set is_active = true"))
    db.commit()
    assert passwords.needs_current_password(db, user, "telegram", long_ago) is True
    assert db.scalar(select(func.count()).select_from(Session)) == 0


def test_notices_are_held_to_the_time_the_worker_has_for_email(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A slow mail server must not keep everything else waiting (D-122)."""
    from markx.worker import outbox

    owner = _confirmed(email_on)
    before = len(email_on.taken)
    _passwords(owner, 2)
    monkeypatch.setattr(outbox, "EMAIL_SECONDS_PER_PASS", 0.0)
    drain(limit=100)
    assert len(email_on.taken) == before
    waiting = "select count(*) from outbox where status = 'pending' and topic <> 'email.notice'"
    assert db.scalar(text(waiting)) == 0


# == what the independent review asked for =========================================================


@pytest.mark.usefixtures("telegram_linking")
def test_telegram_connected_again_by_signing_in_is_told_too(db: DbSession) -> None:
    owner = _registered()
    _connect_telegram(owner)
    assert owner.delete("/me/telegram").status_code == 200
    before = _told(db).count("auth.telegram_connected")
    tg.sign_in(ApiClient(ip="198.51.100.90"), TG, TG_PHONE)
    assert _told(db).count("auth.telegram_connected") == before + 1
    # Signing in while it is connected connects nothing.
    tg.sign_in(ApiClient(ip="198.51.100.91"), TG, TG_PHONE)
    assert _told(db).count("auth.telegram_connected") == before + 1


@pytest.mark.usefixtures("telegram_linking")
def test_signing_in_again_in_the_only_browser_is_no_strange_sign_in(db: DbSession) -> None:
    owner = _registered()
    _connect_telegram(owner)
    tg.sign_in(owner, TG, TG_PHONE)
    assert "auth.new_sign_in" not in _told(db)


def test_with_email_off_a_telegram_sign_in_still_opens_the_way_to_a_new_password(
    db: DbSession,
) -> None:
    """Email is off here, as MarkX ships: a confirmed address does not help."""
    from markx.accounts import passwords

    _registered()
    db.execute(update(User).values(email_confirmed_at=func.now()))
    db.commit()
    assert passwords.email_can_reset(db, _user(db)) is False
    assert passwords.needs_current_password(db, _user(db), "telegram", None) is False


def test_a_new_password_by_a_link_or_by_a_staff_code_is_told(
    email_on: SmtpStandIn, bazaar: Bazaar, db: DbSession
) -> None:
    _, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, "0911000321", StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    used = ApiClient(ip="198.51.100.93").post(
        "/auth/email/recover", json={"email": EMAIL, "code": code, "new_password": NEW_PASSWORD}
    )
    assert used.status_code == 200, used.text
    assert _told(db).count("auth.password_changed") == 1
    db.execute(update(User).where(User.email == EMAIL).values(email_confirmed_at=func.now()))
    db.commit()
    strange = _told(db).count("auth.new_sign_in")
    token = _reset_token(email_on)
    before = len(email_on.taken)
    assert _reset(ApiClient(ip="198.51.100.94"), token, PASSWORD).status_code == 200
    _worker()
    assert _told(db).count("auth.password_changed") == 2
    # In words of its own, not as a strange sign-in as well.
    assert _told(db).count("auth.new_sign_in") == strange
    # They have an order and no Telegram: since D-166 the news of it comes by email too.
    news, *changed = _subjects(email_on)[before:]
    assert "was sent to the shop" in news
    assert ["Your password was changed" in s for s in changed] == [True]


def test_a_notice_is_given_up_a_day_after_it_happened(email_on: SmtpStandIn, db: DbSession) -> None:
    owner = _confirmed(email_on)
    settings_store.set_setting(db, "email.daily_notices", 0)
    db.commit()
    before = len(email_on.taken)
    _passwords(owner, 1)
    _worker()
    waiting = "select count(*) from outbox where topic = 'email.notice' and status = 'pending'"
    assert db.scalar(text(waiting)) == 1
    db.rollback()
    long_ago = (datetime.now(UTC) - timedelta(hours=23, minutes=30)).isoformat()
    db.execute(
        text(
            "update outbox set run_after = now(), payload = "
            "jsonb_set(payload, '{happened_at}', to_jsonb(cast(:at as text))) "
            "where topic = 'email.notice' and status = 'pending'"
        ),
        {"at": long_ago},
    )
    db.commit()
    _worker()
    assert db.scalar(text(waiting)) == 0
    assert len(email_on.taken) == before


def test_the_accounts_own_share_never_holds_back_the_warning(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    _passwords(owner, 6)
    _worker()
    before = len(email_on.taken)
    security.tell(db, _user(db), security.RECOVERY_CODE_ISSUED)
    db.commit()
    _worker()
    assert "recovery code" in _subjects(email_on)[before]


def test_a_notice_that_may_have_gone_out_is_not_sent_twice(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    email_on.answers = {"MESSAGE": HANG_UP}
    _passwords(owner, 1)
    _worker()
    assert db.scalar(
        select(EmailRecord.status).order_by(EmailRecord.created_at.desc()).limit(1)
    ) == "unknown"  # fmt: skip
    email_on.answers = {}
    seen = len(email_on.taken)
    db.execute(text("update outbox set run_after = now() where status = 'pending'"))
    db.commit()
    _worker()
    assert len(email_on.taken) == seen


def test_the_operations_watch_says_when_the_notices_are_used_up(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    from markx.ops import checks

    owner = _confirmed(email_on)
    settings_store.set_setting(db, "email.daily_notices", 1)
    db.commit()
    now = datetime.now(UTC)
    assert "email.notices" not in [f.key for f in checks.email_budget(db, now)]
    _passwords(owner, 1)
    _worker()
    found = {f.key: f.severity for f in checks.email_budget(db, datetime.now(UTC))}
    assert found["email.notices"] == "critical"


@pytest.mark.usefixtures("telegram_linking")
def test_opening_the_mini_app_is_no_strange_sign_in(db: DbSession) -> None:
    """It signs in by itself each time it is opened in the owner's own Telegram."""
    owner = _registered()
    _connect_telegram(owner)
    opened = ApiClient(ip="198.51.100.96").post(
        "/auth/telegram",
        json={"init_data": telegram_init_data(TG)},
        headers={"X-MarkX-Client": "tma"},
    )
    assert opened.status_code == 200, opened.text
    assert "auth.new_sign_in" not in _told(db)
