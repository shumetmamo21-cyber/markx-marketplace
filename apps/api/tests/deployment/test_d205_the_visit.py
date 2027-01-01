"""D-205: the step "google" of the visit to Google Cloud, against stand-ins. Google itself was never
asked. Every test here fails on the code before D-205, which had no such step."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest

from markx.core.config import Config
from tests.deployment.test_d152_google_visit import ETHIOPIC, Answer, Phone, Visited
from tests.deployment.test_d197_the_visit import NAME, _at_the_domain, phone, world
from tests.deployment.test_production_config import production
from tests.standins.google_visit import GoogleAndTheServer

__all__ = ["phone", "world"]  # the fixtures

CLIENT = "123456789012-abc.apps.googleusercontent.com"
SECRET = "GOCSPX-made_up-Secret_1"


@pytest.fixture
def ready(world: GoogleAndTheServer, phone: Phone) -> Iterator[Phone]:
    _at_the_domain(world, phone)
    return phone


def _go(phone: Phone, client: str = CLIENT, secret: str = SECRET) -> Visited:
    rules: list[tuple[str, Answer]] = [
        ("Client ID", client), ("Client secret", secret), ("paste it once more", ""),
    ]  # fmt: skip
    return phone.visit("google", rules=rules)


def test_the_two_words_are_asked_about_and_then_stand_on_the_server(
    world: GoogleAndTheServer, ready: Phone
) -> None:
    done = _go(ready)
    assert done.code == 0, done.text
    assert done.lines == []
    # The address to type at Google stands there, and Google was asked with that very one.
    assert f"https://{NAME}/google" in done.text
    (asked,) = world.google_asked
    assert (asked["client_id"], asked["redirect_uri"]) == (CLIENT, f"https://{NAME}/google")
    env = world.env_file()
    for line in (f"MARKX_GOOGLE_CLIENT_ID='{CLIENT}'", f"MARKX_GOOGLE_CLIENT_SECRET='{SECRET}'"):
        assert f"{line}\n" in env, line
    assert "MARKX_LOG_LEVEL=INFO\n" in env
    assert SECRET not in done.text
    assert Config(**production(google_client_id=CLIENT, google_client_secret=SECRET)).google_on
    for prompt in done.prompts:
        assert ETHIOPIC.search(prompt), prompt
        assert re.search("[A-Za-z]{4}", prompt), prompt


@pytest.mark.parametrize(
    ("says", "code"),
    [
        ("invalid_client", "google_does_not_know_the_client"),
        ("redirect_uri_mismatch", "google_does_not_know_the_address"),
    ],
)
def test_wrong_words_or_a_wrong_address_change_nothing(
    world: GoogleAndTheServer, ready: Phone, says: str, code: str
) -> None:
    before, world.google_says = world.env_file(), says
    done = _go(ready)
    assert code in done.lines[0]
    assert "Nothing was changed" in done.text
    assert world.env_file() == before
    assert SECRET not in done.text


def test_when_google_says_something_else_the_founder_is_asked_to_try_it(
    world: GoogleAndTheServer, ready: Phone
) -> None:
    world.google_says = "something_new"
    done = _go(ready)
    assert done.code == 0, done.text
    assert "Try it yourself" in done.text
    assert CLIENT in world.env_file()


def test_it_waits_for_the_domain_and_enter_leaves_it(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    before = world.env_file()
    assert "the_site_has_no_domain_yet" in _go(phone).lines[0]
    _at_the_domain(world, phone)
    done = _go(phone, secret="")
    assert (done.code, world.google_asked) == (0, [])
    assert "MARKX_GOOGLE" not in before + world.env_file()


@pytest.mark.parametrize("starts_again", [True, False])
def test_when_the_site_does_not_start_with_them_everything_is_as_before(
    world: GoogleAndTheServer, ready: Phone, starts_again: bool
) -> None:
    """The review found that the two words stayed in the file, and the site stood still."""
    before = world.env_file()
    world.api_starts, world.old_starts = False, starts_again
    done = _go(ready)
    assert done.code != 0
    assert world.env_file() == before
    assert world.is_running is starts_again
    assert ("api_did_not_start" if starts_again else "the_site_is_not_running") in done.lines[0]
