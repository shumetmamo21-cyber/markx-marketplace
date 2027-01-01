"""D-205: what the independent review of signing in with Google found. Each test fails on the code before
the repair."""

from __future__ import annotations

import http.client
import re
from pathlib import Path
from typing import Any

import pyotp
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import GoogleSignIn, StaffRole
from tests import google_play
from tests.api.test_d119_email_sign_in import (
    NEW_PASSWORD,
    _connect_telegram,
    _registered,
    _sign_in,
    _user,
)
from tests.api.test_d122_email_links import STAFF_PASSWORD, _make_staff_of, _reset, _reset_token
from tests.api.test_d127_team_invitations import ADMIN
from tests.api.test_d204_deleting_the_own_account import _due, _run
from tests.api.test_d205_signing_in_with_google import (
    GMAIL,
    OWN,
    _begin,
    _come,
    _confirmed,
    _made,
    _told,
    played,
)
from tests.conftest import ApiClient, error_code
from tests.factories import make_staff_link, staff_client
from tests.standins.smtp import SmtpStandIn

__all__ = ["played"]  # the fixture
THIEF = "thief@gmail.com"


# -- never for staff --------------------------------------------------------------------------------


def test_google_never_stands_in_for_telegram_at_the_staffs_door(
    db: DbSession, played: google_play.Google
) -> None:
    person = _made(played)
    secret = _make_staff_of(db, GMAIL)
    step = person.post(
        "/auth/staff/step-up",
        json={"password": STAFF_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert (step.status_code, error_code(step)) == (403, "staff_telegram_required")


def test_an_invitation_to_the_staff_is_not_accepted_with_google(
    db: DbSession, played: google_play.Google
) -> None:
    _, token = make_staff_link(staff_client(db, ADMIN), StaffRole.SUPPORT)
    person = _made(played)
    seen = person.post("/me/team-invitation/view", json={"token": token}).json()
    assert seen["cannot_accept"] == "staff_telegram_required"
    for path, body in (
        ("staff-setup", {"token": token}),
        ("accept", {"token": token, "name": "Sara", "password": STAFF_PASSWORD, "totp_code": "123456"}),
    ):  # fmt: skip
        said = person.post(f"/me/team-invitation/{path}", json=body)
        assert (said.status_code, error_code(said)) == (403, "staff_telegram_required"), path


def test_the_page_for_staff_says_so_to_whoever_came_with_google() -> None:
    page = Path(__file__).parents[3] / "web/src/app/[lang]/admin/sign-in/page.tsx"
    (line,) = [x for x in page.read_text().splitlines() if "const emailSession" in x]
    assert set(re.findall(r'=== "([a-z_]+)"', line)) == {
        "password", "recovery_code", "email_link", "google",
    }  # fmt: skip


# -- one person's deletion is nobody else's ----------------------------------------------------------


def test_who_is_signing_in_now_is_not_disturbed_when_somebody_else_is_deleted(
    db: DbSession, played: google_play.Google
) -> None:
    other = ApiClient()
    waiting = played.choose(_begin(other), GMAIL)
    gone = ApiClient()
    gone.sign_in("0911000077")
    assert gone.post("/me/deletion").status_code == 200
    _due(db)
    _run()
    db.rollback()
    assert len(db.scalars(select(GoogleSignIn.id)).all()) == 1
    assert other.post("/auth/google/back", json=waiting).json()["state"] == "choosing"


# -- the account comes back to its owner --------------------------------------------------------------


def test_a_new_password_by_email_ends_a_google_account_with_another_address(
    email_on: SmtpStandIn, db: DbSession, played: google_play.Google
) -> None:
    _registered(GMAIL)
    _confirmed(db, GMAIL)
    thief = ApiClient()
    assert _sign_in(thief, GMAIL).status_code == 200
    asked = thief.post("/me/google", json={"language": "en"}).json()
    there = thief.post("/auth/google/back", json=played.choose(asked["address"], THIEF)).json()
    assert there["state"] == "connected"
    assert _reset(ApiClient(), _reset_token(email_on, GMAIL), NEW_PASSWORD).status_code == 200
    assert _told(db, _user(db, GMAIL)).count("auth.google_taken_off") == 1
    again = ApiClient()
    assert _come(again, played, THIEF)["state"] == "choosing"
    assert again.get("/me").status_code == 401
    # The owner's own address at Google opens it as before.
    owner = ApiClient()
    assert _come(owner, played, GMAIL)["state"] == "signed_in"


# -- a Google that answers nonsense, and long addresses ------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        http.client.IncompleteRead(b"x"), http.client.BadStatusLine("x"),
        (200, b"[" * 60_000),
    ],
)  # fmt: skip
def test_a_broken_answer_is_no_answer(played: google_play.Google, answer: Any) -> None:
    browser = ApiClient()
    said = played.choose(_begin(browser), GMAIL)
    played.answer = answer
    back = browser.post("/auth/google/back", json=said)
    assert back.status_code == 200, back.text
    assert (back.json()["state"], back.json()["why"]) == ("refused", "away")


@pytest.mark.parametrize("until", [1e300, float("inf"), float("nan"), 10**400])
def test_a_time_that_is_none_is_refused(played: google_play.Google, until: float) -> None:
    browser = ApiClient()
    back = browser.post("/auth/google/back", json=played.choose(_begin(browser), GMAIL, exp=until))
    assert back.status_code == 200, back.text
    assert back.json()["state"] == "refused"


def test_a_long_search_is_gone_back_to_and_one_without_end_is_left_out(
    played: google_play.Google,
) -> None:
    browser = ApiClient()
    for letters, kept in ((60, True), (600, False)):
        where = "/am/search?q=" + "%E1%88%B5" * letters
        begun = browser.post("/auth/google", json={"language": "am", "next": where})
        assert begun.status_code == 201, begun.text
        back = browser.post("/auth/google/back", json=played.choose(begun.json()["address"], GMAIL))
        assert back.json()["next"] == (where if kept else None)


@pytest.mark.usefixtures("email_on")
def test_whoever_has_no_password_gets_an_answer_everywhere(
    played: google_play.Google,
) -> None:
    person = _made(played, OWN)
    said = person.post(
        "/me/email/correct",
        json={"email": "other@example.com", "password": "abc", "language": "en"},
    )
    assert (said.status_code, error_code(said)) == (409, "no_password_yet")


@pytest.mark.usefixtures("telegram_linking")
def test_telegram_is_not_taken_off_with_a_password_that_does_not_exist(
    played: google_play.Google,
) -> None:
    person = _made(played)
    _connect_telegram(person)
    assert person.get("/me/telegram/removal").json()["refusal"] == "needs_email"
