"""D-197: the steps "the domain" and "email" of the visit to Google Cloud, against stand-ins. The real
Google was never asked and nothing was ever bought. Every test here fails on the code before D-197."""

from __future__ import annotations

import json
import os
import re
import signal
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from markx.backup import crypto
from tests.deployment.test_d152_google_visit import (
    ALL_STEPS,
    ETHIOPIC,
    KEY,
    KEYS,
    SIGNER,
    Answer,
    Phone,
    Visited,
    _a_fresh_world,
    _nothing_left_behind,
    _python_of_cloud_shell,
)
from tests.standins.google_visit import (
    HOST,
    MAIL_PASSWORD,
    MAIL_USER,
    OLD_PASSWORD,
    GoogleAndTheServer,
    Refusal,
)

NAME = "abuvo.com"
ME = "Almaz Test Bekele"
PHONE_NUMBER = "+251 912 34 56 78"
STREET = "Bole road 17, house 4"
OWN = "almaz.owner@example.com"
DKIM = [
    f"abc123._domainkey.{NAME} CNAME abc123.dkim.amazonses.com",
    "def456._domainkey CNAME def456.dkim.amazonses.com.",
    f"mail.{NAME}\tMX\t10 feedback-smtp.eu-central-1.amazonses.com",
]


@pytest.fixture
def world(tmp_path: Path) -> Iterator[GoogleAndTheServer]:
    made = GoogleAndTheServer(tmp_path / "world", _python_of_cloud_shell())
    made.make_the_server(
        recovery_key=KEY,
        public_key=crypto.encode_recipient(KEYS.recovery.recipient).strip(),
        signer=SIGNER,
    )
    yield made
    made.stop()


@pytest.fixture
def phone(world: GoogleAndTheServer, tmp_path: Path) -> Phone:
    (tmp_path / "home").mkdir()
    return Phone(world, tmp_path / "home")


def _answers(*first: tuple[str, Answer]) -> list[tuple[str, Answer]]:
    """The founder's answers. `first` come before them."""
    pasted = iter([*DKIM, ""])
    return [
        *first,
        ("Shall I make it yours for good", "y"),
        ("Which name shall the site have", f"https://www.{NAME.capitalize()}/"),
        ("Shall the name be in this Google account", "y"),
        ("Do you want to buy it at this price", "y"),
        ("Shall I buy .* now", "y"),
        ("Your full name", ME),
        ("Your email address", OWN),
        ("Your phone number", PHONE_NUMBER),
        ("Street, woreda", STREET),
        ("City, as in|Region, as in", "Addis Ababa"),
        ("Postal code", "1000"),
        ("Country in two letters", "et"),
        ("Shall I open the site for search engines", "n"),
        ("When they are written, press Enter", ""),
        ("Shall I try another name", "n"),
        ("Which mail service is it", "1"),
        ("The name of its mail server", ""),
        (
            "Paste the lines|The next one, or only Enter|I do not understand",
            lambda _: next(pasted, ""),
        ),
        ("The names of the DKIM lines", ""),
        ("From which address shall the emails come", f"hello@{NAME}"),
        ("Its sign-in name", MAIL_USER),
        ("Paste its password", MAIL_PASSWORD),
    ]


def _go(phone: Phone, *steps: str, first: tuple[tuple[str, Answer], ...] = ()) -> Visited:
    return phone.visit(*steps, rules=_answers(*first))


def _line(world: GoogleAndTheServer, name: str, kind: str) -> list[str]:
    (zone,) = world.zones.values()
    return list(zone["lines"].get((f"{name}.", kind), {}).get("rrdatas", []))


def _nothing_personal_in(text: str) -> None:
    for words in (ME, PHONE_NUMBER, "912345678", "912 34 56 78", STREET):
        assert words not in text, words


# -- the domain -------------------------------------------------------------------------------


def test_the_name_is_bought_after_a_yes_led_to_the_server_and_the_site_moves(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = _go(phone, "domain")
    assert done.code == 0, done.text
    assert done.lines == []
    # Its price was read before the yes, and the server's number is ours for good.
    asked = done.text.index("Do you want to buy it")
    assert "It costs 12.00 USD each year" in done.text[:asked]
    assert world.numbers == {"markx-server-address": "35.234.81.91"}
    assert world.paid == [f"{NAME} 12.00 USD"]
    assert _line(world, NAME, "A") == _line(world, f"www.{NAME}", "A") == ["35.234.81.91"]
    assert f"MARKX_SITE_HOSTNAME={NAME}\n" in world.compose_file()
    assert "MARKX_SEARCH_ENGINES" not in world.compose_file()  # nobody said that word
    # What Google asks for went to Google, and nowhere else: neither on the screen again, nor to
    # the server, nor into a file that stays.
    owner = world.bought[NAME]["contactSettings"]
    assert owner["phoneNumber"] == "+251.912345678"
    assert owner["postalAddress"]["regionCode"] == "ET"
    assert (owner["email"], owner["postalAddress"]["recipients"]) == (OWN, [ME])
    _nothing_personal_in(done.text)
    for path in world.server_root.rglob("*"):
        if path.is_file():
            _nothing_personal_in(path.read_text(errors="replace"))
    _nothing_left_behind(phone)

    # Once more: it is bought once, and nothing changes.
    lines = json.dumps(
        sorted(
            (k[0], k[1], v["rrdatas"]) for z in world.zones.values() for k, v in z["lines"].items()
        )
    )
    again = _go(phone, "domain", first=(("Shall I open the site for search engines", "y"),))
    assert again.code == 0, again.text
    assert world.paid == [f"{NAME} 12.00 USD"]
    assert "is yours already" in again.text
    assert lines == json.dumps(
        sorted(
            (k[0], k[1], v["rrdatas"]) for z in world.zones.values() for k, v in z["lines"].items()
        )
    )
    assert "MARKX_SEARCH_ENGINES=allow\n" in world.compose_file()


@pytest.mark.parametrize(
    ("question", "asked"),
    [("Do you want to buy it at this price", 0), ("Shall I buy .* now", 1)],
)
def test_nothing_is_bought_without_both_yes(
    world: GoogleAndTheServer, phone: Phone, question: str, asked: int
) -> None:
    done = _go(phone, "domain", first=((question, "n"),))
    assert done.code == 0, done.text
    assert (world.paid, world.zones) == ([], {})
    assert sum("get-register" not in c and "register" in c for c in world.calls) == asked
    assert "Nothing was bought" in done.text
    assert f"MARKX_SITE_HOSTNAME={HOST}\n" in world.compose_file()


def test_a_name_that_somebody_has_is_not_offered_and_another_one_is_asked_for(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    names = iter(["not a name", "taken.com", NAME])
    done = _go(
        phone, "domain",
        first=(("Which name shall the site have", lambda _: next(names)), ("Shall I try another", "y")),
    )  # fmt: skip
    assert done.code == 0, done.text
    assert "taken.com: somebody else has it already" in done.text
    assert "That is not a name for a site" in done.text
    assert world.paid == [f"{NAME} 12.00 USD"]
    assert [z["dnsName"] for z in world.zones.values()] == [f"{NAME}."]


def test_an_ending_that_google_does_not_sell_is_said(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.offers["abuvo.africa"] = {"availability": "UNSUPPORTED"}
    done = _go(phone, "domain", first=(("Which name", "abuvo.africa"),))
    assert "Google sells no names with this ending" in done.text
    assert world.paid == []


def test_a_name_whose_owner_everybody_may_read_needs_another_yes(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.offers[NAME] = {
        "supportedPrivacy": ["PUBLIC_CONTACT_DATA"], "domainNotices": ["HSTS_PRELOADED"],
        "yearlyPrice": {"currencyCode": "USD", "units": "14", "nanos": 500_000_000},
    }  # fmt: skip
    done = _go(phone, "domain", first=(("everybody can read your name", "n"),))
    assert world.paid == [], done.text
    done = _go(phone, "domain", first=(("everybody can read your name", "y"),))
    assert done.code == 0, done.text
    assert world.paid == [f"{NAME} 14.50 USD"]


def test_a_name_bought_somewhere_else_shows_the_lines_to_type_there(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    def typed(_: str) -> str:
        world.elsewhere = {(NAME, "A"): ["35.234.81.91"], (f"www.{NAME}", "A"): ["35.234.81.91"]}
        return ""

    done = _go(
        phone, "domain",
        first=(("Shall the name be in this", "n"), ("When they are written", typed)),
    )  # fmt: skip
    assert done.code == 0, done.text
    assert re.search(rf"^ +{NAME} +A +35\.234\.81\.91", done.text, re.M)
    assert re.search(rf"^ +www\.{NAME} +A +35\.234\.81\.91", done.text, re.M)
    assert not [c for c in world.calls if "domains" in c or "dns" in c]
    assert f"MARKX_SITE_HOSTNAME={NAME}\n" in world.compose_file()


def _order(world: GoogleAndTheServer, then: Callable[[str], None]) -> None:
    """`then` happens while Google carries out the order itself."""
    really = world._names

    def names(name: str, words: list[str], flags: dict[str, str]) -> str:
        out = really(name, words, flags)
        if name.endswith("register") and "validate-only" not in flags:
            then(words[0])
        return out

    world._names = names  # type: ignore[method-assign]


def test_an_order_that_failed_is_not_said_to_be_bought_and_can_be_done_again(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    def fails(name: str) -> None:
        if len(world.paid) > 1:
            return
        world.bought[name]["state"] = "REGISTRATION_FAILED"
        raise Refusal("the card was declined")

    _order(world, fails)
    done = _go(phone, "domain")
    assert done.code == 1
    assert f"{NAME} is bought" not in done.text
    assert "I could not see that the name was bought" in done.text
    assert f"MARKX_SITE_HOSTNAME={HOST}\n" in world.compose_file()
    again = _go(phone, "domain")
    assert again.code == 0, again.text
    assert f"An earlier order of {NAME} failed, and was not paid for" in again.text
    assert world.bought[NAME]["state"] == "ACTIVE"
    assert f"MARKX_SITE_HOSTNAME={NAME}\n" in world.compose_file()


@pytest.mark.parametrize("what", ["the phone is gone", "the list is late"])
def test_once_ordered_the_place_for_its_lines_stays(
    world: GoogleAndTheServer, phone: Phone, what: str
) -> None:
    """The order names the place. Taken away, the name would lead nowhere for good."""

    def happens(_: str) -> None:
        if what == "the phone is gone":
            os.kill(phone.pid, signal.SIGHUP)
            time.sleep(1)
        else:
            world.list_is_late = 4
            raise Refusal("deadline exceeded")

    _order(world, happens)
    done = _go(phone, "domain")
    assert done.code != 0
    assert world.paid == [f"{NAME} 12.00 USD"]
    assert [z["dnsName"] for z in world.zones.values()] == [f"{NAME}."]
    assert "Whatever I had changed is put back" not in done.text
    again = _go(phone, "domain")
    assert again.code == 0, again.text
    assert world.paid == [f"{NAME} 12.00 USD"]
    assert "read at another place" not in again.text
    assert f"MARKX_SITE_HOSTNAME={NAME}\n" in world.compose_file()


@pytest.mark.parametrize("yes", ["y", "n"])
def test_a_name_whose_lines_are_read_elsewhere_is_led_here_after_a_yes(
    world: GoogleAndTheServer, phone: Phone, yes: str
) -> None:
    elsewhere = ["ns1.example.net", "ns2.example.net"]
    world.bought[NAME] = {
        "domainName": NAME, "state": "ACTIVE", "dnsSettings": {"customDns": {"nameServers": elsewhere}},
    }  # fmt: skip
    done = _go(phone, "domain", first=(("Shall I lead it here", yes),))
    assert "ns1.example.net, ns2.example.net" in done.text
    now = world.bought[NAME]["dnsSettings"]["customDns"]["nameServers"]
    if yes == "y":
        assert done.code == 0, done.text
        (zone,) = world.zones.values()
        assert now == zone["nameServers"]
    else:
        assert done.code == 1
        assert now == elsewhere
        assert f"MARKX_SITE_HOSTNAME={HOST}\n" in world.compose_file()


def test_a_name_is_led_here_only_when_its_lines_stand(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    """A name that is led to an empty place leads nowhere, and that is not put back."""
    elsewhere = ["ns1.example.net", "ns2.example.net"]
    world.bought[NAME] = {
        "domainName": NAME, "state": "ACTIVE", "dnsSettings": {"customDns": {"nameServers": elsewhere}},
    }  # fmt: skip
    really = world._lines

    def lines(name: str, words: list[str], flags: dict[str, str]) -> str:
        if name.endswith("record-sets create"):
            raise Refusal("quota")
        return really(name, words, flags)

    world._lines = lines  # type: ignore[method-assign]
    done = _go(phone, "domain", first=(("Shall I lead it here", "y"),))
    assert done.code == 1
    assert world.bought[NAME]["dnsSettings"]["customDns"]["nameServers"] == elsewhere
    world._lines = really  # type: ignore[method-assign]
    assert _go(phone, "domain", first=(("Shall I lead it here", "y"),)).code == 0
    led = next(i for i, call in enumerate(world.calls) if "configure dns" in call)
    assert sum("record-sets create" in call for call in world.calls[:led]) >= 2


def test_a_name_that_google_has_switched_off_is_said(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.bought[NAME] = {"domainName": NAME, "state": "SUSPENDED"}
    done = _go(phone, "domain")
    assert done.code == 1
    assert "does not work now (SUSPENDED)" in done.text
    assert world.paid == []


def test_an_earlier_servers_number_does_not_stand_in_the_way(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.numbers["markx-server-address"] = "34.1.2.3"
    done = _go(phone, "domain")
    assert done.code == 0, done.text
    assert world.numbers["markx-server-address-35-234-81-91"] == "35.234.81.91"


def test_the_monitor_looks_at_the_domain_in_the_same_visit(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    begun: list[int] = []

    def begin(_: str) -> str:
        number = int(re.findall(r"=+ (\d) / 8 =+", phone.seen)[-1])
        begun.append(number)
        return "y" if number == 6 or (number == 2 and begun.count(2) == 2) else "n"

    chosen = iter(["2", ""])
    done = _go(
        phone,
        first=(("Shall I do this now", begin), ("type its number", lambda _: next(chosen)),
               ("To which email address shall the alert", OWN)),
    )  # fmt: skip
    looks = {c["monitoredResource"]["labels"]["host"] for c in world.checks.values()}
    assert looks == {NAME}, done.text[-1500:]


@pytest.mark.parametrize("what", ["the name", "the certificate"])
def test_what_does_not_come_yet_leaves_the_site_where_it_is_and_says_why(
    world: GoogleAndTheServer, phone: Phone, what: str
) -> None:
    first: tuple[tuple[str, Answer], ...] = ()
    if what == "the name":
        first = (("Shall the name be in this", "n"),)
    else:
        world.certificate_comes = False
    done = _go(phone, "domain", first=first)
    assert done.code == 1
    assert "leads nowhere yet" in done.text if what == "the name" else "no certificate" in done.text
    assert "the_site_has_not_moved_yet" in done.lines[0]
    assert "The site works at the address where it was" in done.text
    assert f"MARKX_SITE_HOSTNAME={HOST}\n" in world.compose_file()
    paid = list(world.paid)
    # An hour later: the rest, and nothing is bought twice.
    world.certificate_comes = True
    world.elsewhere = {(NAME, "A"): ["35.234.81.91"], (f"www.{NAME}", "A"): ["35.234.81.91"]}
    assert _go(phone, "domain", first=first).code == 0
    assert world.paid == paid
    assert f"MARKX_SITE_HOSTNAME={NAME}\n" in world.compose_file()


def test_without_a_number_of_its_own_no_name_is_bought(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = _go(phone, "domain", first=(("Shall I make it yours for good", "n"),))
    assert "the_number_is_not_ours" in done.lines[0]
    assert (world.paid, world.numbers) == ([], {})


def test_an_older_version_on_the_server_is_said_before_anything(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    (world.server_root / "opt/markx/infra/production/domain.sh").unlink()
    done = _go(phone, "domain")
    assert "the_server_has_an_older_version" in done.lines[0]
    assert world.numbers == {}


# -- email from it ----------------------------------------------------------------------------


def _at_the_domain(world: GoogleAndTheServer, phone: Phone) -> None:
    assert _go(phone, "domain").code == 0


def test_a_mail_service_is_set_up_with_its_lines_and_tried(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    _at_the_domain(world, phone)
    (zone,) = world.zones.values()
    # Somebody proved the name to a service once: that line stays, and so does no second SPF.
    zone["lines"][(f"{NAME}.", "TXT")] = {
        "name": f"{NAME}.", "type": "TXT", "ttl": 300,
        "rrdatas": ['"google-site-verification=x"', '"v=spf1 -all"'],
    }  # fmt: skip
    done = _go(phone, "email", first=(("^$", ""),))
    assert done.code == 0, done.text
    assert _line(world, f"abc123._domainkey.{NAME}", "CNAME") == ["abc123.dkim.amazonses.com."]
    assert _line(world, f"def456._domainkey.{NAME}", "CNAME") == ["def456.dkim.amazonses.com."]
    assert _line(world, f"mail.{NAME}", "MX") == ["10 feedback-smtp.eu-central-1.amazonses.com."]
    assert _line(world, f"_dmarc.{NAME}", "TXT") == ['"v=DMARC1; p=none"']
    texts = _line(world, NAME, "TXT")
    assert '"google-site-verification=x"' in texts
    env = world.env_file()
    for line in (
        f"MARKX_EMAIL_ADDRESS='hello@{NAME}'", f"MARKX_EMAIL_SMTP_USER='{MAIL_USER}'",
        "MARKX_EMAIL_SMTP_SERVER='email-smtp.eu-central-1.amazonaws.com'",
        f"MARKX_EMAIL_SMTP_PASSWORD='{MAIL_PASSWORD}'", "MARKX_EMAIL_DKIM='abc123,def456'",
    ):  # fmt: skip
        assert f"{line}\n" in env, line
    assert "MARKX_LOG_LEVEL=INFO\n" in env  # the rest of the file stays
    assert world.running[1] == MAIL_PASSWORD
    assert "GENUINE: yes" in done.text
    for secret in (MAIL_USER, MAIL_PASSWORD, OLD_PASSWORD):
        assert secret not in done.text


def test_an_spf_line_joins_the_one_before(world: GoogleAndTheServer, phone: Phone) -> None:
    _at_the_domain(world, phone)
    (zone,) = world.zones.values()
    # Two lines count as none, and whoever sent from this name before still does (D-206).
    zone["lines"][(f"{NAME}.", "TXT")] = {
        "name": f"{NAME}.", "type": "TXT", "ttl": 300, "rrdatas": ['"a=b"', '"v=spf1 include:_spf.google.com -all"'],
    }  # fmt: skip
    pasted = iter(
        ["nonsense", "@ TXT v=spf1 include:amazonses.com,x ~all", "k TXT " + "A" * 300, ""]
    )
    done = _go(
        phone,
        "email",
        first=(("Paste the lines|next one|do not understand", lambda _: next(pasted)),),
    )
    assert done.code == 0, done.text
    assert _line(world, NAME, "TXT") == [
        '"a=b"',
        '"v=spf1 include:_spf.google.com include:amazonses.com,x -all"',
    ]
    # A long one goes in pieces of 255 letters.
    assert _line(world, f"k.{NAME}", "TXT") == ['"' + "A" * 255 + '" "' + "A" * 45 + '"']


def test_a_service_that_refuses_brings_the_mailbox_before_back(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    _at_the_domain(world, phone)
    before = world.env_file()
    world.mail_services = {}
    done = _go(phone, "email")
    assert "the_mail_service_refused" in done.lines[0]
    assert "the old one is back" in done.text
    assert (world.env_file(), world.running[1]) == (before, OLD_PASSWORD)
    assert MAIL_PASSWORD not in done.text


def test_email_waits_for_the_domain(world: GoogleAndTheServer, phone: Phone) -> None:
    done = _go(phone, "email")
    assert "the_site_has_no_domain_yet" in done.lines[0]
    assert OLD_PASSWORD in world.env_file()


def test_every_question_of_both_steps_is_in_amharic_and_in_english(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = _go(phone, "domain", "email")
    assert done.code == 0, done.text
    for prompt in done.prompts:
        assert ETHIOPIC.search(prompt), prompt
        assert re.search("[A-Za-z]{4}", prompt), prompt


# -- each call fails once -----------------------------------------------------------------------


@pytest.mark.parametrize("how", ["refused", "lost"])
@pytest.mark.parametrize("step", ["domain", "email"])
def test_every_call_fails_once(tmp_path: Path, step: str, how: str) -> None:
    def ready(folder: Path) -> tuple[GoogleAndTheServer, Phone]:
        world, phone = _a_fresh_world(folder)
        if step == "email":
            _at_the_domain(world, phone)
            world.calls.clear()
            world.arguments.clear()
        return world, phone

    good, phone = ready(tmp_path / "good")
    try:
        assert _go(phone, step).code == 0
    finally:
        good.stop()
    calls = list(good.calls)
    assert len(calls) > 10

    def one_fails(index: int) -> None:
        world, phone = ready(tmp_path / f"{index}")
        try:
            paid = list(world.paid)
            before = world.env_file()
            world.fail_at, world.fail_how = index, how
            done = _go(phone, step)
            where = f"{step} {how} at {index}: {world.calls[index]}\n{done.text}"
            assert "8 / 8" in done.text, where
            _nothing_personal_in(done.text)
            assert list((phone.home / "tmp").iterdir()) == [], where
            if done.code:
                assert len(done.lines) == 1, where
                assert done.lines[0].startswith(
                    f"MARKX-VISIT step {ALL_STEPS.index(step) + 1} {step} | at:"
                )
                assert "unexpected" not in done.lines[0], where
                if step == "email" and "server new-email" not in where:
                    assert world.env_file() == before, where
                # The place for the lines goes when nothing was ordered. Once ordered it stays: the
                # order names it, and only Google knows whether it was carried out.
                call = world.calls[index]
                ordered = "registrations register" in call and "--validate-only" not in call
                if step == "domain" and not ordered and not world.paid and "NOT PUT BACK" not in done.lines[0]:  # fmt: skip
                    assert world.zones == {}, where
            world.fail_at = None
            again = _go(phone, step)
            where = f"{where}\n--- again ---\n{again.text}"
            assert again.code == 0, where
            # Whatever answer was lost, the name is paid for once.
            assert world.paid == (paid or [f"{NAME} 12.00 USD"]), where
            assert f"MARKX_SITE_HOSTNAME={NAME}\n" in world.compose_file(), where
            if step == "email":
                assert world.running[1] == MAIL_PASSWORD, where
        finally:
            world.stop()

    with ThreadPoolExecutor(max_workers=4) as side_by_side:
        for one in [side_by_side.submit(one_fails, i) for i in range(2, len(calls))]:
            one.result()
