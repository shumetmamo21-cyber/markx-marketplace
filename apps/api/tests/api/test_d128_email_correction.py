"""An email address that is not confirmed yet can be corrected (F-38, option b,
decided by the founder; D-128), with the limits and the equal answers of
D-122.

Every test goes the whole way, as those of D-122: the website's request, the
worker, a mail server on this machine, and the link out of the email it was
given. Nothing reaches a real mail server or a real person.

Each test fails on the code before D-128, which had no way to correct an
address.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import email_links, passwords
from markx.accounts.models import EmailLink, StaffRole, User
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.db import get_engine
from markx.core.models import RateLimitCounter
from markx.notifications.models import Notification
from markx.ops import retention
from tests.api.test_d119_email_sign_in import PASSWORD, _registered, _sign_in, _user
from tests.api.test_d122_email_links import (
    _ask,
    _confirm,
    _confirmed,
    _on_the_road,
    _token,
    _waiting,
    _worker,
)
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client
from tests.standins.smtp import SmtpStandIn

TYPO = "abebe@exmaple.com"
RIGHT = "abebe@example.com"
SARA = "sara@example.com"


@pytest.fixture(autouse=True)
def _room_before_the_clock_turns() -> None:
    """MarkX counts by the clock: by days, by hours, and by the quarters of an
    hour for which wrong passwords pause a sign-in. A test that asks until it
    is refused never begins in the last moments of one, or its count would
    begin again halfway (D-126)."""
    left = 900 - time.time() % 900
    if left < 20:
        time.sleep(left + 0.1)


def _correct(
    client: ApiClient, email: str = RIGHT, password: str = PASSWORD, language: str = "en"
) -> Any:
    body = {"email": email, "password": password, "language": language}
    return client.post("/me/email/correct", json=body)


def _mail(standin: SmtpStandIn) -> list[str]:
    return [taken.recipient for taken in standin.taken]


def _addresses(client: ApiClient) -> tuple[Any, Any, Any]:
    me = client.get("/me").json()
    return me["email"], me["new_email"], me["email_confirmed"]


def _set(db: DbSession, key: str, value: Any) -> None:
    settings_store.set_setting(db, key, value)
    db.commit()


# == the whole way ===============================================================================


def test_a_mistyped_address_is_corrected_once_its_own_link_is_opened(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered(TYPO)
    _worker()
    old = _token(email_on, "confirm-email")
    assert _addresses(owner) == (TYPO, None, False)

    asked = _correct(owner, "  Abebe@Example.COM ")
    assert (asked.status_code, asked.json()) == (202, {"ok": True})
    assert _addresses(owner) == (TYPO, RIGHT, False)
    # The old link has ended at once, before the new one is even on its way.
    assert (_confirm(owner, old).status_code, _addresses(owner)) == (400, (TYPO, RIGHT, False))
    _worker()
    assert _mail(email_on) == [TYPO, RIGHT]
    new = _token(email_on, "confirm-email")

    # Until it is opened the account is what it was: a second mistake would
    # lock nobody out.
    assert _sign_in(ApiClient(ip="198.51.100.31"), TYPO).status_code == 200
    assert _sign_in(ApiClient(ip="198.51.100.32"), RIGHT).status_code == 401

    opened = _confirm(owner, new)
    assert opened.status_code == 200, opened.text
    assert _addresses(owner) == (RIGHT, None, True)
    assert _sign_in(ApiClient(ip="198.51.100.33"), RIGHT).status_code == 200
    assert _sign_in(ApiClient(ip="198.51.100.34"), TYPO).status_code == 401
    # Pressed again it says so again, and changes nothing.
    when = _user(db, RIGHT).email_confirmed_at
    assert _confirm(owner, new).json()["email_confirmed"] is True
    assert _user(db, RIGHT).email_confirmed_at == when
    # A confirmed address: "Forgot password?" reaches it from now on.
    assert _ask(ApiClient(ip="198.51.100.35"), RIGHT).status_code == 202
    _worker()
    # The notice that the address was corrected (D-130), then the link.
    assert _mail(email_on) == [TYPO, RIGHT, RIGHT, RIGHT]
    assert "new email address" in str(email_on.taken[2].message["Subject"])
    _token(email_on, "reset-password")

    # Written down for MarkX's staff without the addresses, and told to the
    # person inside MarkX.
    entries = db.scalars(
        select(AuditLog)
        .where(AuditLog.action.in_(("account.email_correction_asked", "account.email_corrected")))
        .order_by(AuditLog.id)
    ).all()
    assert [e.action for e in entries] == [
        "account.email_correction_asked", "account.email_corrected",
    ]  # fmt: skip
    assert entries[0].before == {"email": "a…@exmaple.com"}
    assert entries[0].after == {"email": "a…@example.com"}
    assert entries[1].before == {"email": "a…@exmaple.com"}
    assert entries[1].after is not None
    assert entries[1].after["email"] == "a…@example.com"
    told = db.scalars(
        select(Notification.template).where(Notification.user_id == _user(db, RIGHT).id)
    )
    assert list(told).count("auth.email_corrected") == 1
    for table in ("audit_log", "outbox", "email_messages", "email_links", "rate_limit_counters"):
        for row in db.scalars(text(f"select row_to_json(t)::text from {table} t")):
            assert RIGHT not in row, table
            assert TYPO not in row, table


def test_a_correction_can_be_corrected_and_taken_back(email_on: SmtpStandIn, db: DbSession) -> None:
    _set(db, "auth.email_requests_per_ip_per_hour", 50)
    owner = _registered(TYPO)
    assert _correct(owner, "abebe@exampel.com").status_code == 202
    _worker()
    first = _token(email_on, "confirm-email")
    assert _correct(owner, RIGHT).status_code == 202
    assert _addresses(owner) == (TYPO, RIGHT, False)
    _worker()
    second = _token(email_on, "confirm-email")
    # Only the last one counts, whoever opens which first.
    assert _confirm(owner, first).status_code == 400
    assert _addresses(owner) == (TYPO, RIGHT, False)
    assert _confirm(owner, second).status_code == 200
    assert _addresses(owner) == (RIGHT, None, True)

    # The account's own address, typed again, takes a correction back.
    other = _registered("sara@exmaple.com", ip="203.0.113.41")
    assert _correct(other, SARA).status_code == 202
    assert _correct(other, "sara@exmaple.com").status_code == 202
    assert _addresses(other) == ("sara@exmaple.com", None, False)
    _worker()
    assert email_on.taken[-1].recipient == "sara@exmaple.com"
    assert _confirm(other, _token(email_on, "confirm-email")).status_code == 200
    assert _addresses(other) == ("sara@exmaple.com", None, True)


def test_a_request_that_still_waits_sends_nothing_to_the_old_address(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """The first confirmation is still in the worker's queue when the person
    sees the mistake: the stranger who has the mistyped address gets nothing."""
    owner = _registered(TYPO)
    assert _correct(owner).status_code == 202
    assert len(_waiting(db)) == 2
    _worker()
    assert _mail(email_on) == [RIGHT]
    # Asked for again it goes to the corrected address too.
    again = owner.post("/me/email/confirmation", json={"language": "am"})
    assert again.status_code == 202
    _worker()
    assert _mail(email_on) == [RIGHT, RIGHT]
    # Two links are open now; using one ends the other (D-122).
    assert _confirm(owner, _token(email_on, "confirm-email")).status_code == 200
    db.rollback()
    still_open = select(func.count(EmailLink.id)).where(
        EmailLink.used_at.is_(None), EmailLink.revoked_at.is_(None)
    )
    assert db.scalar(still_open) == 0


# == who may ==========================================================================================


def test_a_correction_needs_the_password_and_wrong_ones_pause_only_this_sign_in(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered(TYPO)
    _worker()
    link = _token(email_on, "confirm-email")
    db.rollback()
    counted = set(db.scalars(select(RateLimitCounter.bucket)))
    # The password first: with a wrong one "no address" reads the same.
    typed = [RIGHT, "no address"]
    for n in range(settings_store.get_int(db, "auth.password_failures_before_pause")):
        wrong = _correct(owner, typed[n % 2], password="not the password")
        assert (wrong.status_code, error_code(wrong)) == (400, "current_password_wrong")
    paused = _correct(owner)
    assert (paused.status_code, error_code(paused)) == (429, "current_password_paused")
    # Nothing was changed, nothing counted against anybody's emails, and the
    # link that is on its way still works.
    assert _addresses(owner) == (TYPO, None, False)
    db.rollback()
    new = set(db.scalars(select(RateLimitCounter.bucket))) - counted
    assert not [bucket for bucket in new if bucket.startswith("email:")]
    assert _waiting(db) == []
    # The same person, signed in elsewhere, is not held up by it.
    elsewhere = ApiClient(ip="198.51.100.41")
    assert _sign_in(elsewhere, TYPO).status_code == 200
    assert _correct(elsewhere).status_code == 202
    assert _confirm(owner, link).status_code == 400  # ended by the correction


def test_the_password_is_looked_at_ten_times_an_hour_here_and_for_a_new_one_together(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Looking at a password keeps a processor busy for a moment. Uncounted,
    one account with its own right password could have kept MarkX busy for
    everybody (found in the review), and whoever has somebody's session would
    have got more guesses by using both ways."""
    owner = _registered(TYPO)
    looked: list[bool] = []
    real = passwords.verify_password

    def look(stored: str, typed: str) -> bool:
        looked.append(True)
        return real(stored, typed)

    monkeypatch.setattr(passwords, "verify_password", look)
    answers = [_correct(owner, "no address") for _ in range(12)]
    assert [a.status_code for a in answers] == [422] * 10 + [429] * 2
    assert (error_code(answers[0]), error_code(answers[-1])) == ("email_invalid", "rate_limited")
    assert len(looked) == 10
    changed = owner.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": "another long one 42"}
    )
    assert (changed.status_code, error_code(changed), len(looked)) == (429, "rate_limited", 10)
    # It is this account's count and nobody else's.
    assert _correct(_registered("sara@exmaple.com", ip="203.0.113.47"), SARA).status_code == 202
    assert _addresses(owner) == (TYPO, None, False)


def test_only_an_address_that_is_not_confirmed_yet_is_corrected(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    done = _confirmed(email_on)
    refused = _correct(done, "abebe.kebede@example.com")
    assert (refused.status_code, error_code(refused)) == (409, "email_already_confirmed")
    assert _addresses(done) == (RIGHT, None, True)
    # An account without an address adds one, as before (D-119).
    phone = ApiClient(ip="203.0.113.42")
    phone.sign_in("0911000321")
    refused = _correct(phone, SARA)
    assert (refused.status_code, error_code(refused)) == (409, "no_password_yet")
    # Nobody signed in, and a staff session, change nobody's address.
    assert _correct(ApiClient(ip="203.0.113.43")).status_code == 401
    staff = staff_client(db, "0911000300", StaffRole.SUPPORT)
    assert _correct(staff).status_code == 403
    # What is no address is refused as everywhere.
    owner = _registered(TYPO, ip="203.0.113.44")
    odd = _correct(owner, "abebe at example")
    assert (odd.status_code, error_code(odd)) == (422, "email_invalid")
    assert _addresses(owner) == (TYPO, None, False)


def test_while_email_is_off_no_address_is_corrected(
    mail_server: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered(TYPO)
    refused = _correct(owner)
    assert (refused.status_code, error_code(refused)) == (403, "email_sending_off")
    assert _addresses(owner) == (TYPO, None, False)
    assert mail_server.connections == 0


def test_the_email_about_a_corrected_address_says_where_to_sign_in(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """The new address signs nobody in before it is confirmed, so its email
    must not send people to a sign-in that cannot work (found in the review).
    It never names the old one: nobody has shown yet whose inbox this is."""
    ordinary = f"to the {BRAND} account that has this address; if you are not, {BRAND} asks you"
    corrected = "sign in with the one you used until now"
    owner = _registered(TYPO)
    _worker()
    assert _correct(owner).status_code == 202
    _worker()
    first, second = (taken.part("plain") for taken in email_on.taken)
    assert ordinary in first
    assert corrected not in first
    for words in (corrected, "እስካሁን በተጠቀሙበት አድራሻ ይግቡ"):
        assert words in second
    assert ordinary not in second
    assert TYPO not in second


def test_a_link_to_the_corrected_address_works_in_its_time_and_not_after_it_was_ended(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(email_links, "ASKED_PER_HOUR", 9)
    owner = _registered(TYPO)
    assert _correct(owner).status_code == 202
    _worker()
    ended = _token(email_on, "confirm-email")
    # Corrected to something else and back again: the link from before went to
    # the very address that waits now, and is over all the same.
    assert _correct(owner, SARA).status_code == 202
    assert _correct(owner).status_code == 202
    assert _confirm(owner, ended).status_code == 400
    _worker()
    late = _token(email_on, "confirm-email")
    db.execute(
        text(
            "update email_links set created_at = created_at - interval '2 days', "
            "expires_at = expires_at - interval '2 days'"
        )
    )
    db.commit()
    assert _confirm(owner, late).status_code == 400
    assert _addresses(owner) == (TYPO, RIGHT, False)


def test_two_accounts_that_wait_for_one_address_each_have_a_link_of_their_own(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    links = {}
    people = {
        name: _registered(f"{name}@exmaple.com", ip=f"203.0.113.{n}")
        for n, name in ((48, "one"), (49, "two"))
    }
    for name, person in people.items():
        assert _correct(person).status_code == 202
        _worker()
        links[name] = _token(email_on, "confirm-email")
    refused = _confirm(people["two"], links["one"])
    assert (refused.status_code, error_code(refused)) == (400, "email_link_invalid")
    for name, person in people.items():
        assert _addresses(person) == (f"{name}@exmaple.com", RIGHT, False)
    assert _confirm(people["two"], links["two"]).status_code == 200


def test_the_link_of_a_correction_works_only_signed_in_to_that_account(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered(TYPO)
    assert _correct(owner).status_code == 202
    _worker()
    link = _token(email_on, "confirm-email")
    stranger = _registered("stranger@example.com", ip="203.0.113.45")
    refused = _confirm(stranger, link)
    assert (refused.status_code, error_code(refused)) == (400, "email_link_invalid")
    assert _confirm(ApiClient(ip="203.0.113.46"), link).status_code == 401
    assert _addresses(owner) == (TYPO, RIGHT, False)
    assert _confirm(owner, link).status_code == 200


# == the equal answers of D-122 =======================================================================


def _work(client: ApiClient, email: str) -> tuple[Any, list[str]]:
    """The answer, and every statement the database was asked."""
    asked: list[str] = []

    def note(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        asked.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", note)
    try:
        return _correct(client, email), asked
    finally:
        event.remove(engine, "before_cursor_execute", note)


def test_the_answer_is_the_same_whether_or_not_another_account_has_the_address(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """The founder's rule of D-122. Making an account and adding an address
    still say when one is taken (P-119-9); a correction sends an email, so it
    says nothing."""
    sara = _confirmed(email_on, SARA, ip="203.0.113.50")
    first = _registered("one@exmaple.com", ip="203.0.113.51")
    second = _registered("two@exmaple.com", ip="203.0.113.52")
    _worker()
    before = len(email_on.taken)

    taken, work_taken = _work(first, SARA)
    free, work_free = _work(second, "nobody@example.com")
    assert (
        (taken.status_code, taken.json()) == (free.status_code, free.json()) == (202, {"ok": True})
    )
    # The same steps for both, so the same time: nobody looked.
    assert work_taken == work_free
    assert _addresses(first) == ("one@exmaple.com", SARA, False)
    assert _addresses(second) == ("two@exmaple.com", "nobody@example.com", False)
    waiting = _waiting(db)
    assert [set(message) for message in waiting] == [set(waiting[0])] * 2

    # Only the worker looks, and tells nobody: no email to Sara, who has the
    # address, and nothing in her account.
    _worker()
    assert _mail(email_on)[before:] == ["nobody@example.com"]
    assert _addresses(first)[1] == SARA
    told = db.scalars(
        select(Notification.template).where(Notification.user_id == _user(db, SARA).id)
    )
    assert "auth.email_corrected" not in list(told)
    # Asking again says the same to both, too.
    answers = [
        client.post("/me/email/confirmation", json={"language": "en"}) for client in (first, second)
    ]
    assert [(a.status_code, a.json()) for a in answers] == [(202, {"ok": True})] * 2
    _worker()
    assert _mail(email_on)[before:] == ["nobody@example.com"] * 2
    assert _addresses(sara) == (SARA, None, True)


def test_an_address_somebody_else_gets_first_stays_theirs(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """A correction reserves nothing. Whoever opens its link has the inbox, so
    that person is told why it does not work any more."""
    owner = _registered(TYPO)
    assert _correct(owner).status_code == 202
    _worker()
    link = _token(email_on, "confirm-email")
    other = _registered(RIGHT, ip="203.0.113.53")
    refused = _confirm(owner, link)
    assert (refused.status_code, error_code(refused)) == (409, "email_in_use")
    assert _addresses(owner) == (TYPO, RIGHT, False)
    assert _addresses(other) == (RIGHT, None, False)
    assert _sign_in(ApiClient(ip="198.51.100.51"), RIGHT).json()["me"]["id"] == other.get("/me").json()["id"]  # fmt: skip


# == the limits of D-122 ==============================================================================


def test_one_account_gets_no_more_emails_by_correcting_its_address(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Three an hour for one account (P-122-4), whatever they are for: its
    first confirmation and two corrections. What is refused changes nothing."""
    owner = _registered(TYPO)
    assert _correct(owner, "abebe1@example.com").status_code == 202
    assert _correct(owner, "abebe2@example.com").status_code == 202
    _worker()
    link = _token(email_on, "confirm-email")
    refused = _correct(owner, "abebe3@example.com")
    assert (refused.status_code, error_code(refused)) == (429, "email_requests_paused")
    assert _addresses(owner) == (TYPO, "abebe2@example.com", False)
    _worker()
    assert _mail(email_on) == ["abebe2@example.com"]
    assert _confirm(owner, link).status_code == 200


def test_one_inbox_gets_no_more_emails_by_corrections_and_nobody_learns_whose_it_is(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Five an hour for one inbox (P-122-4), from however many accounts, also
    where one of them has the address and would otherwise keep a share of its
    own: that would show that somebody has it."""
    _confirmed(email_on, SARA, ip="203.0.113.60")  # 1 of the 5 for Sara's inbox
    people = [_registered(f"person{n}@exmaple.com", ip=f"198.51.{100 + n}.7") for n in range(12)]
    answers = {}
    for address, group in ((SARA, people[:6]), ("free@example.com", people[6:])):
        answers[address] = [_correct(person, address) for person in group]
    # The first was Sara's own confirmation, so hers is used up one sooner;
    # the answers themselves are the same.
    assert [a.status_code for a in answers[SARA]] == [202] * 4 + [429] * 2
    assert [a.status_code for a in answers["free@example.com"]] == [202] * 5 + [429]
    assert {error_code(a[-1]) for a in answers.values()} == {"email_address_paused"}
    before = len(email_on.taken)
    _worker()
    assert _mail(email_on)[before:].count(SARA) == 0
    assert _mail(email_on)[before:].count("free@example.com") == 5


def test_one_network_gets_no_more_emails_by_corrections(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The limit of a network counts them too (P-122-3): first those kept for
    people who are signed in there, then everyone else's. What is refused
    changes nothing, and takes nothing of what the same person may still ask
    for somewhere else."""
    people = [_registered(f"person{n}@exmaple.com", ip=f"203.0.{110 + n}.10") for n in range(4)]
    monkeypatch.setattr(email_links, "OURS_PER_NETWORK_PER_DAY", 2)
    _set(db, "auth.email_requests_per_network_per_day", 1)
    here = [_on_the_road(person, "198.51.100.33") for person in people]
    answers = [_correct(person, f"right{n}@example.com") for n, person in enumerate(here)]
    assert [a.status_code for a in answers] == [202] * 3 + [429]
    assert {error_code(_correct(here[3])) for _ in range(4)} == {"email_requests_paused"}
    assert _addresses(people[3]) == ("person3@exmaple.com", None, False)
    # Their own three an hour: the first confirmation, and two more elsewhere.
    assert [_correct(people[3]).status_code for _ in range(3)] == [202, 202, 429]


def test_no_link_is_promised_while_no_email_goes_out(email_on: SmtpStandIn, db: DbSession) -> None:
    owner = _registered(TYPO)
    _worker()
    link = _token(email_on, "confirm-email")
    _set(db, "email.daily_confirmations", 1)
    refused = _correct(owner)
    assert (refused.status_code, error_code(refused)) == (503, "email_unavailable_now")
    assert _addresses(owner) == (TYPO, None, False)
    assert _confirm(owner, link).status_code == 200


# == what is kept =====================================================================================


def test_a_correction_nobody_confirms_is_dropped_after_a_week(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """It may be a mistake, or somebody else's address (P-128-2)."""
    owner = _registered(TYPO)
    assert _correct(owner).status_code == 202
    now = datetime.now(UTC)
    retention.prune(db, now + retention.NEW_EMAIL_KEPT - timedelta(hours=1))
    db.commit()
    assert _addresses(owner) == (TYPO, RIGHT, False)
    retention.prune(db, now + retention.NEW_EMAIL_KEPT + timedelta(hours=1))
    db.commit()
    assert _addresses(owner) == (TYPO, None, False)
    dropped = db.scalars(
        select(AuditLog.after).where(AuditLog.action == "retention.prune").order_by(AuditLog.id)
    ).all()
    assert dropped[-1] is not None
    assert dropped[-1]["email_corrections_dropped"] == 1


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        ("new_email = 'Upper@Example.com', new_email_asked_at = now()", "lower_case_format"),
        ("new_email = 'no address', new_email_asked_at = now()", "lower_case_format"),
        ("new_email = 'a@example.com'", "with_its_time"),
        ("new_email_asked_at = now()", "with_its_time"),
        ("new_email = email, new_email_asked_at = now()", "corrects_an_unconfirmed_one"),
        (
            "new_email = 'a@example.com', new_email_asked_at = now(), email_confirmed_at = now()",
            "corrects_an_unconfirmed_one",
        ),
    ],
)
def test_the_database_keeps_a_correction_what_it_is(db: DbSession, changes: str, rule: str) -> None:
    _registered(TYPO)
    with pytest.raises(IntegrityError, match=f"ck_users_new_email_{rule}"):
        db.execute(text(f"update users set {changes} where email = '{TYPO}'"))
    db.rollback()


def test_two_accounts_may_wait_for_one_address(db: DbSession) -> None:
    """The column is not unique on purpose: a second account that waits would
    otherwise be refused, and so be told that somebody else does."""
    _registered("one@exmaple.com", ip="203.0.113.61")
    _registered("two@exmaple.com", ip="203.0.113.62")
    db.execute(text(f"update users set new_email = '{RIGHT}', new_email_asked_at = now()"))
    db.commit()
    assert db.scalar(select(func.count()).select_from(User).where(User.new_email == RIGHT)) == 2
