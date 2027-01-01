"""D-206: the visit to Google Cloud leads from a mail service back to Gmail, and joins the line that says
who may send from the name (SPF) to the one that is there. Against stand-ins; each fails on the code
before D-206."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.deployment.test_d152_google_visit import Phone
from tests.deployment.test_d197_the_visit import NAME, _at_the_domain, _go, phone, world
from tests.standins.google_visit import MAIL_PASSWORD, NEW_PASSWORD, GoogleAndTheServer

__all__ = ["phone", "world"]  # the fixtures

BOX = "almaz.site@gmail.com"
VISIT = Path(__file__).resolve().parents[4] / "infra/production/google_visit.py"


def _visit() -> Any:
    spec = importlib.util.spec_from_file_location("the_visit_itself", VISIT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look there
    spec.loader.exec_module(module)
    return module


def _back(phone: Phone, password: str = NEW_PASSWORD) -> Any:
    return _go(
        phone, "email",
        first=(
            ("Which mail service is it", "5"), ("From which Gmail address", BOX),
            ("app password of that mailbox", password),
        ),
    )  # fmt: skip


def test_from_a_mail_service_back_to_gmail(world: GoogleAndTheServer, phone: Phone) -> None:
    _at_the_domain(world, phone)
    assert _go(phone, "email").code == 0
    assert f"MARKX_EMAIL_SMTP_PASSWORD='{MAIL_PASSWORD}'\n" in world.env_file()
    lines = dict(next(iter(world.zones.values()))["lines"])
    done = _back(phone)
    assert done.code == 0, done.text
    env = world.env_file()
    for line in (
        f"MARKX_EMAIL_ADDRESS='{BOX}'", "MARKX_EMAIL_SMTP_SERVER='smtp.gmail.com'",
        "MARKX_EMAIL_SMTP_USER=''", "MARKX_EMAIL_DKIM=''",
        f"MARKX_EMAIL_SMTP_PASSWORD='{NEW_PASSWORD}'",
    ):  # fmt: skip
        assert f"{line}\n" in env, line
    assert "399" in done.text  # Gmail sends far fewer a day
    assert NEW_PASSWORD not in done.text
    # Nothing at the name was touched: another day it is needed again.
    assert dict(next(iter(world.zones.values()))["lines"]) == lines


def test_a_wrong_password_of_gmail_leaves_the_service_as_it_is(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    _at_the_domain(world, phone)
    assert _go(phone, "email").code == 0
    before = world.env_file()
    done = _back(phone, "wrongwrongwrongw")
    assert "the_mail_service_refused" in done.lines[0]
    assert world.env_file() == before


@pytest.mark.parametrize(
    ("there", "joined"),
    [
        (["v=spf1 -all"], "v=spf1 include:amazonses.com -all"),
        (["v=spf1 include:_spf.google.com ~all"], "v=spf1 include:_spf.google.com include:amazonses.com ~all"),
        (["v=spf1 a mx ip4:192.0.2.1 ?all"], "v=spf1 a mx ip4:192.0.2.1 include:amazonses.com ?all"),
        # It is there already, in other letters: once is enough.
        (["v=spf1 include:AmazonSES.com ~all"], "v=spf1 include:AmazonSES.com ~all"),
        # Two lines counted as none: now there is one.
        (["v=spf1 mx ~all", "v=spf1 a -all"], "v=spf1 mx a include:amazonses.com ~all"),
        (["v=spf1 redirect=mail.example.com"], "v=spf1 include:mail.example.com include:amazonses.com ~all"),
        # Beside an "all" nobody reads a redirect.
        (["v=spf1 mx redirect=mail.example.com -all"], "v=spf1 mx include:amazonses.com -all"),
        ([], "v=spf1 include:amazonses.com ~all"),
    ],
)  # fmt: skip
def test_one_line_says_who_may_send(there: list[str], joined: str) -> None:
    new = "v=spf1 include:amazonses.com ~all"
    assert _visit()._joined_spf([f'"{one}"' for one in [*there, new]]) == f'"{joined}"'


def test_a_service_whose_line_leads_elsewhere_may_send_too() -> None:
    joined = _visit()._joined_spf
    leads = '"v=spf1 redirect=_spf.mail.example.net"'
    assert joined(['"v=spf1 mx ~all"', leads]) == '"v=spf1 mx include:_spf.mail.example.net ~all"'
    both = joined(['"v=spf1 redirect=one.example.com"', leads])
    assert both == '"v=spf1 include:one.example.com include:_spf.mail.example.net ~all"'


def test_the_services_own_sender_joins_also_when_nobody_pasted_it(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    _at_the_domain(world, phone)
    (zone,) = world.zones.values()
    zone["lines"][(f"{NAME}.", "TXT")] = {
        "name": f"{NAME}.", "type": "TXT", "ttl": 300, "rrdatas": ['"v=spf1 mx -all"'],
    }  # fmt: skip
    assert _go(phone, "email").code == 0
    assert zone["lines"][(f"{NAME}.", "TXT")]["rrdatas"] == [
        '"v=spf1 mx include:amazonses.com -all"'
    ]
