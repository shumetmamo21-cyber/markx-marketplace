"""D-205: signing in with Google. All of it is new, so every test here fails on the code before."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import google, google_sign_in
from markx.accounts.models import GoogleSignIn, Session, User, UserStatus
from markx.core import settings_store
from markx.core.config import Config, get_config
from markx.notifications.models import Notification
from tests import google_play
from tests.api.test_d119_email_sign_in import (
    NEW_PASSWORD,
    PASSWORD,
    _connect_telegram,
    _registered,
    _sign_in,
    _user,
)
from tests.api.test_d122_email_links import _make_staff_of, _reset, _reset_token
from tests.api.test_d204_deleting_the_own_account import _due, _found, _run
from tests.conftest import ApiClient, error_code
from tests.deployment.test_production_config import production
from tests.standins.smtp import SmtpStandIn

GMAIL = "abebe@gmail.com"
OWN = "abebe@example.com"


@pytest.fixture
def played(monkeypatch: pytest.MonkeyPatch) -> google_play.Google:
    config = get_config().model_copy(
        update={
            "google_client_id": google_play.CLIENT_ID,
            "google_client_secret": SecretStr(google_play.CLIENT_SECRET),
        }
    )
    monkeypatch.setattr(google, "get_config", lambda: config)
    it = google_play.Google()
    monkeypatch.setattr(google, "transport", it)
    return it


def _begin(client: ApiClient, **body: Any) -> str:
    started = client.post("/auth/google", json={"language": "en", **body})
    assert started.status_code == 201, started.text
    return str(started.json()["address"])


def _come(
    client: ApiClient, it: google_play.Google, email: str = GMAIL, **claims: Any
) -> dict[str, Any]:
    """The whole way: the button, the account at Google, and back."""
    back = client.post("/auth/google/back", json=it.choose(_begin(client), email, **claims))
    assert back.status_code == 200, back.text
    return dict(back.json())


def _made(it: google_play.Google, email: str = GMAIL, **claims: Any) -> ApiClient:
    client = ApiClient()
    assert _come(client, it, email, **claims)["state"] == "choosing"
    made = client.post("/auth/google/create", json={})
    assert (made.status_code, made.json()["state"]) == (200, "signed_in"), made.text
    return client


def _confirmed(db: DbSession, email: str) -> None:
    db.execute(update(User).where(User.email == email).values(email_confirmed_at=datetime.now(UTC)))
    db.commit()


def _told(db: DbSession, user: User) -> list[str]:
    return list(
        db.scalars(
            select(Notification.template)
            .where(Notification.user_id == user.id)
            .order_by(Notification.created_at, Notification.id)
        )
    )


def _people(db: DbSession) -> int:
    return int(db.scalar(select(func.count()).select_from(User)) or 0)


# -- it is there only with both words ------------------------------------------------------------


def test_without_the_two_words_nobody_sees_it_and_nothing_works() -> None:
    client = ApiClient()
    assert client.get("/auth/methods").json()["google"] is False
    for path, body in (
        ("/auth/google", {"language": "en"}),
        ("/auth/google/back", {"state": "x", "code": "y"}),
        ("/auth/google/create", {}),
        ("/auth/google/old-way", {"password": "p"}),
    ):
        no = client.post(path, json=body)
        assert (no.status_code, error_code(no)) == (503, "google_sign_in_unavailable"), path


def test_one_setting_takes_it_away(db: DbSession, played: google_play.Google) -> None:
    client = ApiClient()
    assert client.get("/auth/methods").json()["google"] is True
    waiting = played.choose(_begin(client), GMAIL)
    settings_store.set_setting(db, "auth.google_enabled", False)
    db.commit()
    assert client.get("/auth/methods").json()["google"] is False
    assert client.post("/auth/google/back", json=waiting).status_code == 503
    assert played.asked == 0


@pytest.mark.parametrize(
    ("words", "said"),
    [
        ({"google_client_id": google_play.CLIENT_ID}, "come together"),
        ({"google_client_secret": google_play.CLIENT_SECRET}, "come together"),
        ({"google_client_id": "me", "google_client_secret": "long enough"}, "client ID"),
        (
            {"google_client_id": google_play.CLIENT_ID, "google_client_secret": "a b"},
            "client secret",
        ),
        (
            {"google_client_id": google_play.CLIENT_ID, "google_client_secret": "change-me-please"},
            "client secret",
        ),
        ({"google_played_at": "http://127.0.0.1:1"}, "laptop"),
    ],
)
def test_a_server_does_not_begin_with_half_of_it(words: dict[str, str], said: str) -> None:
    with pytest.raises(ValidationError, match=said):
        Config(**production(**words))


def test_empty_lines_mean_that_there_is_no_google() -> None:
    nothing = production(google_client_id="", google_client_secret=" ")
    assert Config(**nothing).google_on is False
    both = production(
        google_client_id=google_play.CLIENT_ID, google_client_secret=google_play.CLIENT_SECRET
    )
    assert Config(**both).google_on is True


# -- somebody new is asked --------------------------------------------------------------------------


def test_somebody_new_is_asked_and_then_has_an_account(
    db: DbSession, played: google_play.Google
) -> None:
    client = ApiClient()
    before = _people(db)
    asked = _come(client, played, name="  Abebe   Kebede ")
    assert (asked["state"], asked["email"]) == ("choosing", GMAIL)
    assert _people(db) == before
    assert client.get("/me").status_code == 401
    # The page was thrown away meanwhile: it is asked again.
    assert client.post("/auth/google/back", json={}).json()["state"] == "choosing"
    made = client.post("/auth/google/create", json={}).json()
    assert (made["state"], made["is_new_account"]) == ("signed_in", True)
    me = client.get("/me").json()
    assert (me["email"], me["email_confirmed"], me["has_password"]) == (GMAIL, True, False)
    assert (me["name"], me["google"], me["only_google"]) == ("Abebe Kebede", GMAIL, True)
    assert me["sign_in_method"] == "google"
    # Nothing of what Google said stays in the way there.
    row = db.scalars(select(GoogleSignIn)).one()
    assert (row.status, row.google_sub, row.email, row.name) == ("done", None, None, None)
    # The next time there is no question, and no second account.
    again = ApiClient()
    assert _come(again, played)["state"] == "signed_in"
    assert again.get("/me").json()["id"] == me["id"]


def test_the_page_to_go_on_to_comes_back(played: google_play.Google) -> None:
    client = ApiClient()
    address = _begin(client, next="/en/checkout")
    back = client.post("/auth/google/back", json=played.choose(address, GMAIL)).json()
    assert (back["state"], back["next"]) == ("choosing", "/en/checkout")
    assert client.post("/auth/google/create", json={}).json()["next"] == "/en/checkout"


def test_an_address_that_google_does_not_vouch_for_is_not_confirmed(
    db: DbSession, played: google_play.Google
) -> None:
    me = _made(played, OWN).get("/me").json()
    assert (me["email"], me["email_confirmed"], me["google"]) == (OWN, False, OWN)


def test_a_company_that_google_runs_vouches_for_its_people(played: google_play.Google) -> None:
    assert _made(played, OWN, hd="example.com").get("/me").json()["email_confirmed"] is True


# -- an account that is there ----------------------------------------------------------------------


def test_the_same_confirmed_address_opens_and_the_owner_is_told(
    db: DbSession, played: google_play.Google
) -> None:
    there = _registered(GMAIL)
    _confirmed(db, GMAIL)
    me = there.get("/me").json()["id"]
    client = ApiClient()
    assert _come(client, played, "Abebe@Gmail.com")["state"] == "signed_in"
    assert client.get("/me").json()["id"] == me
    told = _told(db, _user(db, GMAIL))
    assert "auth.google_connected" in told
    assert "auth.new_sign_in" in told
    # The password still opens it too.
    assert _sign_in(ApiClient(), GMAIL).status_code == 200


def test_an_address_nobody_confirmed_needs_the_old_way_first(
    db: DbSession, played: google_play.Google
) -> None:
    """Whoever wrote the address there may be somebody else."""
    _registered(GMAIL)
    client = ApiClient()
    assert _come(client, played)["state"] == "old_way"
    assert client.get("/me").status_code == 401
    assert client.post("/auth/google/create", json={}).json()["state"] == "old_way"
    wrong = client.post("/auth/google/old-way", json={"password": "not the password"})
    assert (wrong.status_code, _user(db, GMAIL).google_sub) == (401, None)
    done = client.post("/auth/google/old-way", json={"password": PASSWORD})
    assert (done.status_code, done.json()["connected"]) == (200, True), done.text
    user = _user(db, GMAIL)
    assert user.google_sub is not None
    # Google vouches for this very address: confirmed now.
    assert user.email_confirmed_at is not None
    assert _come(ApiClient(), played)["state"] == "signed_in"


def test_a_confirmed_address_that_google_does_not_vouch_for_needs_it_too(
    db: DbSession, played: google_play.Google
) -> None:
    """The address may have another owner today than when Google was told of it."""
    _registered(OWN)
    _confirmed(db, OWN)
    assert _come(ApiClient(), played, OWN)["state"] == "old_way"
    assert _user(db).google_sub is None


def test_somebody_with_another_address_connects_the_account_that_is_there(
    db: DbSession, played: google_play.Google
) -> None:
    there = _registered(OWN)
    client, before = ApiClient(), _people(db)
    assert _come(client, played)["state"] == "choosing"
    done = client.post("/auth/google/old-way", json={"email": OWN, "password": PASSWORD})
    assert (done.status_code, done.json()["connected"]) == (200, True), done.text
    assert client.get("/me").json()["id"] == there.get("/me").json()["id"]
    user = _user(db)
    # The address of the account stays, and nobody confirmed that one.
    assert (user.google_email, user.email_confirmed_at, _people(db)) == (GMAIL, None, before)


def test_an_account_has_one_google_account(db: DbSession, played: google_play.Google) -> None:
    _registered(GMAIL)
    _confirmed(db, GMAIL)
    assert _come(ApiClient(), played)["state"] == "signed_in"
    other = _come(ApiClient(), played, sub="somebody-else")
    assert (other["state"], other["why"]) == ("refused", "other_google")


def test_the_address_at_google_opens_nothing_by_itself(
    db: DbSession, played: google_play.Google
) -> None:
    """It changed there: the number is the same, and so is the account."""
    client = _made(played)
    now = _come(ApiClient(), played, "new@gmail.com", sub=f"sub-of-{GMAIL}")
    assert now["state"] == "signed_in"
    assert client.get("/me").json()["email"] == GMAIL


# -- never for staff, nor for who may not come in -------------------------------------------------------


def test_never_for_staff(db: DbSession, played: google_play.Google) -> None:
    client = _made(played)
    _make_staff_of(db, GMAIL)
    no = _come(ApiClient(), played)
    assert (no["state"], no["why"]) == ("refused", "staff")
    assert client.get("/me").status_code == 200  # signed in before


def test_staff_cannot_connect_it_either(db: DbSession, played: google_play.Google) -> None:
    client = _registered(OWN)
    _make_staff_of(db, OWN)
    no = client.post("/me/google", json={"language": "en"})
    assert (no.status_code, error_code(no)) == (403, "google_not_for_staff")


def test_a_blocked_account_stays_shut(db: DbSession, played: google_play.Google) -> None:
    _made(played)
    db.execute(update(User).where(User.email == GMAIL).values(status=UserStatus.BLOCKED.value))
    db.commit()
    no = _come(ApiClient(), played)
    assert (no["state"], no["why"]) == ("refused", "blocked")


# -- what comes back is looked at ------------------------------------------------------------------------


def test_only_the_browser_that_began_and_only_once(
    db: DbSession, played: google_play.Google
) -> None:
    """A link that somebody sends, with their own code, signs nobody in to their account."""
    client, other = ApiClient(), ApiClient()
    _begin(other)
    sent = played.choose(_begin(client), GMAIL)
    no = other.post("/auth/google/back", json=sent).json()
    assert (no["state"], no["why"]) == ("refused", "expired")
    assert ApiClient().post("/auth/google/back", json=sent).json()["why"] == "expired"
    assert played.asked == 0
    assert client.post("/auth/google/back", json=sent).json()["state"] == "choosing"
    assert client.post("/auth/google/back", json=sent).json()["why"] == "expired"
    assert played.asked == 1


def test_it_ends_when_its_time_is_over(db: DbSession, played: google_play.Google) -> None:
    client = ApiClient()
    late = played.choose(_begin(client), GMAIL)
    db.execute(
        text(
            "update google_sign_ins set created_at = now() - interval '1 hour', expires_at = now()"
        )
    )
    db.commit()
    assert client.post("/auth/google/back", json=late).json()["why"] == "expired"
    assert played.asked == 0


@pytest.mark.parametrize(
    ("claims", "why"),
    [
        ({"iss": "https://accounts.example.com"}, "expired"),
        ({"aud": "somebody-else.apps.googleusercontent.com"}, "expired"),
        ({"aud": [google_play.CLIENT_ID, "x"]}, "expired"),
        ({"azp": "somebody-else.apps.googleusercontent.com"}, "expired"),
        ({"nonce": "of another question"}, "expired"),
        ({"exp": 1_700_000_000}, "expired"),
        ({"exp": "later"}, "expired"),
        ({"sub": ""}, "expired"),
        ({"email_verified": False}, "no_address"),
        ({"email_verified": None}, "no_address"),
        ({"email": "አበበ@gmail.com"}, "no_address"),
    ],
)
def test_an_answer_that_is_not_for_this_question_opens_nothing(
    db: DbSession, played: google_play.Google, claims: dict[str, Any], why: str
) -> None:
    _made(played)
    played.other_claims = claims
    client, before = ApiClient(), _people(db)
    no = _come(client, played)
    assert (no["state"], no["why"]) == ("refused", why)
    assert client.get("/me").status_code == 401
    assert _people(db) == before


@pytest.mark.parametrize(
    "answer",
    [
        TimeoutError("slow"), OSError("no way there"), (500, b"oh"), (200, b"not json"),
        (200, b"{}"), (200, b'{"id_token": "a.b"}'), (200, b'{"id_token": "a.!!.c"}'),
        (401, b'{"error": "invalid_client"}'),
    ],
)  # fmt: skip
def test_while_google_is_away_the_person_reads_so(
    db: DbSession, played: google_play.Google, answer: Any
) -> None:
    played.answer = answer
    no = _come(ApiClient(), played)
    assert (no["state"], no["why"]) == ("refused", "away")
    played.answer = None
    assert _come(ApiClient(), played)["state"] == "choosing"


def test_who_says_no_at_google_is_told_so(played: google_play.Google) -> None:
    client = ApiClient()
    state = played.choose(_begin(client), GMAIL)["state"]
    no = client.post("/auth/google/back", json={"state": state}).json()
    assert (no["state"], no["why"]) == ("refused", "stopped")


# -- on the account page ------------------------------------------------------------------------------------


def test_connecting_it_needs_proof_and_this_very_session(
    db: DbSession, played: google_play.Google
) -> None:
    client = _registered(OWN)
    db.execute(update(Session).values(created_at=datetime.now(UTC) - timedelta(hours=1)))
    db.commit()
    no = client.post("/me/google", json={"language": "en"})
    assert error_code(no) == "account_password_required"
    wrong = client.post("/me/google", json={"language": "en", "password": "not it at all"})
    assert wrong.status_code == 400
    yes = client.post("/me/google", json={"language": "en", "password": PASSWORD})
    assert yes.status_code == 201, yes.text
    back = played.choose(yes.json()["address"], GMAIL)
    assert client.post("/auth/google/back", json=back).json()["state"] == "connected"
    me = client.get("/me").json()
    assert (me["google"], me["only_google"], me["email"]) == (GMAIL, False, OWN)
    assert "auth.google_connected" in _told(db, _user(db))


def test_it_is_connected_to_nobody_who_signed_in_meanwhile(
    db: DbSession, played: google_play.Google
) -> None:
    client = _registered(OWN)
    back = played.choose(
        client.post("/me/google", json={"language": "en"}).json()["address"], GMAIL
    )
    client.post("/auth/sign-out")
    _registered("other@example.com", ip="203.0.113.11")
    assert _sign_in(client, "other@example.com").status_code == 200
    no = client.post("/auth/google/back", json=back).json()
    assert (no["state"], no["why"]) == ("refused", "signed_out")
    assert db.scalar(select(func.count()).where(User.google_sub.is_not(None))) == 0


def test_a_google_account_belongs_to_one_account(db: DbSession, played: google_play.Google) -> None:
    _made(played)
    client = _registered(OWN)
    back = played.choose(
        client.post("/me/google", json={"language": "en"}).json()["address"], GMAIL
    )
    no = client.post("/auth/google/back", json=back).json()
    assert (no["state"], no["why"]) == ("refused", "in_use")


def test_the_only_way_in_stays(db: DbSession, played: google_play.Google) -> None:
    client = _made(played)
    no = client.request("DELETE", "/me/google")
    assert (no.status_code, error_code(no)) == (409, "google_is_the_only_way")


def test_with_a_password_it_can_be_taken_off_and_the_owner_is_told(
    db: DbSession, played: google_play.Google
) -> None:
    client = _registered(GMAIL)
    _confirmed(db, GMAIL)
    with_google = ApiClient()
    assert _come(with_google, played)["state"] == "signed_in"
    db.execute(update(Session).values(created_at=datetime.now(UTC) - timedelta(hours=1)))
    db.commit()
    assert error_code(client.request("DELETE", "/me/google")) == "account_password_required"
    assert client.post("/me/prove", json={"password": PASSWORD}).status_code == 200
    done = client.request("DELETE", "/me/google")
    assert (done.status_code, done.json()["google"]) == (200, None), done.text
    assert "auth.google_taken_off" in _told(db, _user(db, GMAIL))
    # What it had opened is shut; whoever took it off goes on.
    assert with_google.get("/me").status_code == 401
    assert client.get("/me").status_code == 200


@pytest.mark.usefixtures("telegram_linking")
def test_telegram_is_another_way_too(db: DbSession, played: google_play.Google) -> None:
    client = _made(played)
    _connect_telegram(client)
    assert client.get("/me").json()["only_google"] is False
    assert client.request("DELETE", "/me/google").status_code == 200
    me = client.get("/me").json()
    # The address stays for news, and a link by email can choose a password.
    assert (me["email"], me["email_confirmed"], me["has_password"]) == (GMAIL, True, False)


# -- with what was there before ------------------------------------------------------------------------------


def test_a_link_by_email_gives_it_a_password(
    email_on: SmtpStandIn, db: DbSession, played: google_play.Google
) -> None:
    _made(played)
    new = ApiClient()
    done = _reset(new, _reset_token(email_on, GMAIL), NEW_PASSWORD)
    assert done.status_code == 200, done.text
    me = new.get("/me").json()
    assert (me["has_password"], me["google"]) == (True, GMAIL)
    assert _sign_in(ApiClient(), GMAIL, NEW_PASSWORD).status_code == 200


def test_an_address_that_comes_back_to_its_owner_leaves_google_behind(
    email_on: SmtpStandIn, db: DbSession, played: google_play.Google
) -> None:
    """Somebody made the account with an address at Google that is not theirs any more. Its owner
    opens the link in the mailbox (D-131), and that Google account opens nothing afterwards."""
    _made(played, OWN)
    done = _reset(ApiClient(), _reset_token(email_on, OWN), NEW_PASSWORD)
    assert done.status_code == 200, done.text
    user = _user(db)
    assert (user.google_sub, user.google_email) == (None, None)
    assert _come(ApiClient(), played, OWN)["state"] == "old_way"


def test_a_password_is_never_right_for_an_account_without_one(
    db: DbSession, played: google_play.Google
) -> None:
    _made(played)
    wrong, nobody = _sign_in(ApiClient(), GMAIL), _sign_in(ApiClient(), "nobody@gmail.com")
    assert (wrong.status_code, error_code(wrong)) == (nobody.status_code, error_code(nobody))


def test_a_deleted_account_lets_google_go(db: DbSession, played: google_play.Google) -> None:
    client = _made(played)
    gone = client.get("/me").json()["id"]
    asked = client.post("/me/deletion")
    assert asked.status_code in (200, 201), asked.text
    _due(db)
    assert _run() == 1
    assert _found(db, GMAIL, "sub-of-") == []
    db.expire_all()
    user = db.get(User, gone)
    assert user is not None
    assert (user.status, user.google_sub, user.google_email) == ("deleted", None, None)
    assert _come(ApiClient(), played)["state"] == "choosing"


def test_what_is_over_goes(db: DbSession, played: google_play.Google) -> None:
    _begin(ApiClient())
    now = datetime.now(UTC)
    assert google_sign_in.clear(db, now) == 0
    assert google_sign_in.clear(db, now + timedelta(days=2)) == 1
