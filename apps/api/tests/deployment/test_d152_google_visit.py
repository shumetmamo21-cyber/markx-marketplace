"""One visit to Google Cloud (D-152): the whole script, against stand-ins.

`infra/production/google_visit.py` runs as the founder runs it, as a program
of its own that asks and is answered, with `gcloud`, the server and Google
played by `tests/standins/google_visit.py`. The real Google was never asked:
docs/runbooks/one-visit-to-google-cloud.md says which lines never met it.

What is held here: every step does what it says and can be done twice; every
single call of every step fails once, in both ways a call can fail, and then
what was changed is put back, one line for the architect is printed, the next
step is offered, and the step succeeds when it is done again; and no secret is
ever printed, but for the key, when the founder says yes.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import pty
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from markx.backup import crypto
from markx.core.brand import BRAND
from tests.standins.google_visit import (
    ACCOUNT,
    BACKUPS,
    NEW_PASSWORD,
    NEW_TOKEN,
    OLD_PASSWORD,
    OLD_TOKEN,
    OTHER_BOTS_TOKEN,
    PICTURES,
    GoogleAndTheServer,
)

ROOT = Path(__file__).resolve().parents[4]
VISIT = ROOT / "infra/production/google_visit.py"
RUNBOOK = ROOT / "docs/runbooks/one-visit-to-google-cloud.md"
ETHIOPIC = re.compile("[\u1200-\u137f]")
OLD, NEW = "roles/storage.objectViewer", "roles/storage.legacyObjectReader"
EMAIL = "founder.alerts@example.com"
STEPS = ("pictures", "monitor", "key", "drill", "secrets")
# With the two of D-197, which tests/deployment/test_d197_the_visit.py walks.
ALL_STEPS = (*STEPS, "domain", "email")
KEYS = crypto.generate_keys()
KEY = crypto.encode_recovery(KEYS.recovery).strip()
SIGNER = crypto.encode_signer(KEYS.signing.signer).strip()
SECRET = "markx-recovery-20261202T101112Z"
STORED = {SECRET: [KEY], "markx-signer-public-20261202T101112Z": [SIGNER]}

Answer = str | Callable[[str], str]


@dataclass
class Visited:
    text: str
    code: int
    prompts: list[str] = field(default_factory=list)

    @property
    def lines(self) -> list[str]:
        """The lines for the architect, as they came (each is printed again at the end)."""
        found = [x for x in self.text.splitlines() if x.startswith("MARKX-VISIT ")]
        return list(dict.fromkeys(found))


class Phone:
    """The founder: reads what is on the screen and answers. The first rule whose
    words stand in the newest question gives the answer."""

    def __init__(self, world: GoogleAndTheServer, home: Path) -> None:
        self.world, self.home = world, home

    def visit(self, *steps: str, rules: list[tuple[str, Answer]] | None = None,
              environ: dict[str, str] | None = None, terminal: bool = False) -> Visited:  # fmt: skip
        paper: dict[int, str] = {}

        def begin(question: str) -> str:
            number = int(re.findall(r"=+ (\d) / 7 =+", self.seen)[-1])
            return "y" if ALL_STEPS[number - 1] in steps else "n"

        def write_down(question: str) -> str:
            number = int(re.findall(r"group (\d+) of 17", question)[-1])
            paper[number] = re.findall(r"^([0-9A-F]{4})$", question, re.M)[-1]
            return ""

        def read_from_paper(question: str) -> str:
            return paper[int(re.findall(r"Type group (\d+)", question)[-1])]

        standard: list[tuple[str, Answer]] = [
            ("Shall I do this now", begin),
            ("Type its number|type its number", ""),
            ("To which (email )?address", EMAIL),
            ("is this right", "y"),
            ("Has the test email arrived", "y"),
            ("Shall I show the key", "y"),
            ("Write it on paper", write_down),
            ("Compare all of them with your paper", ""),
            ("Type group", read_from_paper),
            ("take the key off the server now", "y"),
            ("new token of the Telegram bot", NEW_TOKEN),
            ("new app password of the Gmail", NEW_PASSWORD),
        ]
        every = [*(rules or []), *standard]
        env = {
            "PATH": f"{self.world.bin}:/usr/bin:/bin", "HOME": str(self.home), "LANG": "C.UTF-8",
            "TMPDIR": str(self.home / "tmp"), "NO_PROXY": "*", "no_proxy": "*",
            "MARKX_VISIT_TEST": "1", "MARKX_VISIT_TEST_MEMORY": str(self.home / "memory"), "MARKX_VISIT_TEST_PICTURES": f"{self.world.url}/media",
            "MARKX_VISIT_TEST_STORAGE": f"{self.world.url}/storage",
            "MARKX_VISIT_TEST_SITE": f"{self.world.url}/site",
            "MARKX_VISIT_TEST_REPOSITORY": str(self.world.server_root / "opt/markx"),
            **(environ or {}),
        }  # fmt: skip
        for name in ("tmp", "memory"):
            (self.home / name).mkdir(exist_ok=True)
        keyboard = None
        if terminal:  # a real terminal, which shows what is typed unless it is told not to
            keyboard, there = pty.openpty()
        process = subprocess.Popen(
            [self.world.python, str(VISIT)], stdin=there if terminal else subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=self.home,
        )  # fmt: skip
        self.pid = process.pid
        if terminal:
            os.close(there)
        assert process.stdout is not None
        self.seen, newest, raw, prompts = "", "", b"", []
        while piece := os.read(process.stdout.fileno(), 65536):
            raw += piece
            text = raw.decode("utf-8", errors="ignore")
            newest += text[len(self.seen) :]
            self.seen = text
            if newest.endswith("> "):
                prompts.append(newest)
                answer = next((a for words, a in every if re.search(words, newest)), None)
                assert answer is not None, f"no answer for: {newest[-600:]}"
                question, newest = newest, ""
                typed = (answer(question) if callable(answer) else answer).encode() + b"\n"
                if keyboard is not None:
                    if typed == b"\n\n":  # a double tap: the second comes a moment later
                        os.write(keyboard, b"\n")
                        time.sleep(0.1)
                        typed = b"\n"
                    os.write(keyboard, typed)
                    continue
                assert process.stdin is not None
                with contextlib.suppress(BrokenPipeError):  # the visit is over
                    process.stdin.write(typed)
                    process.stdin.flush()
        self.echoed = ""
        if keyboard is not None:
            with contextlib.suppress(OSError):  # the other end is closed when all is read
                while piece := os.read(keyboard, 65536):
                    self.echoed += piece.decode()
            os.close(keyboard)
        if process.stdin is not None:
            with contextlib.suppress(BrokenPipeError):
                process.stdin.close()
        process.stdout.close()
        self.paper = paper
        return Visited(self.seen, process.wait(60), prompts)


def _python_of_cloud_shell() -> str:
    """Cloud Shell has Python 3.12: the oldest the script must run on, when it is here."""
    return "/usr/bin/python3.12" if Path("/usr/bin/python3.12").exists() else sys.executable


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
    home = tmp_path / "home"
    home.mkdir()
    return Phone(world, home)


def _everybody(world: GoogleAndTheServer) -> set[str]:
    return {role for member, role in world.roles if member == "allUsers"}


def _nothing_left_behind(phone: Phone) -> None:
    assert list((phone.home / "tmp").iterdir()) == []
    # What the drill pulled goes; when Docker did not answer, it stays rather than another.
    assert "sha256:there-before" in phone.world.images
    if not phone.world.failed.startswith("docker-here image"):
        assert phone.world.images == {"sha256:there-before"}
    assert list((phone.home / "memory").iterdir()) == []
    assert not [n for n in phone.world.pictures if n.startswith("visit-check/")]


def _no_secret_in(text: str) -> None:
    raw = KEY.split(":")[1]
    hexed = KEYS.recovery.private.private_bytes_raw().hex()
    for secret in (raw, hexed, hexed.upper(), OLD_TOKEN, NEW_TOKEN, OLD_PASSWORD, NEW_PASSWORD,
                   "ya29."):  # fmt: skip
        assert secret not in text


# -- the whole visit --------------------------------------------------------------------------


def test_the_whole_visit_once_and_once_more(world: GoogleAndTheServer, phone: Phone) -> None:
    first = phone.visit(*STEPS)
    assert first.code == 0, first.text
    assert first.lines == []
    # 1. everybody opens, nobody lists
    assert _everybody(world) == {NEW}
    # 2. two looks every five minutes, an alert for each, one address, no test left
    assert {c["httpCheck"]["path"] for c in world.checks.values()} == {"/", "/api/v1/healthz/ready"}
    assert {c["period"] for c in world.checks.values()} == {"300s"}
    assert {p["userLabels"]["markx"] for p in world.policies.values()} == {"visit"}
    assert len(world.policies) == 2
    assert world.test_mails == [EMAIL]
    # 3. in Secret Manager, on paper, away from the server
    assert world.secrets == STORED
    assert "".join(phone.paper[n] for n in range(1, 17)).lower() == (
        KEYS.recovery.private.private_bytes_raw().hex()
    )
    assert world.keys_on_the_server() == []
    # 4. a drill that could only read, entered on the server
    assert [d["passed"] for d in world.drills] == [True]
    assert world.drills[0]["seen"] == {"read": 200, "delete": 405, "write": 405, "another": 403}
    # 5. the new secrets, running
    assert world.running == (NEW_TOKEN, NEW_PASSWORD)
    assert (
        world.server_root / "etc/markx/secrets/telegram-bot-token"
    ).read_text().strip() == NEW_TOKEN
    _nothing_left_behind(phone)
    _no_secret_in(first.text)

    before = (list(world.roles), dict(world.checks), dict(world.policies), dict(world.channels))
    second = phone.visit(*STEPS)
    assert second.code == 0, second.text
    assert before == (world.roles, world.checks, world.policies, world.channels)
    assert world.secrets == STORED
    assert "already away from the server" in second.text
    _nothing_left_behind(phone)
    _no_secret_in(second.text)


def test_a_visit_without_a_single_yes_changes_nothing(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit()
    assert done.code == 0
    assert world.calls == ["gcloud auth list", "gcloud projects describe"]
    assert done.text.count("left out") == len(ALL_STEPS)


def test_every_question_is_asked_in_amharic_and_in_english(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit(*STEPS)
    for prompt in done.prompts:
        assert ETHIOPIC.search(prompt), prompt
        assert re.search("[A-Za-z]{4}", prompt), prompt
    # The price stands before the yes, for every step.
    for prompt in [p for p in done.prompts if "Shall I do this now" in p]:
        assert "Price:" in prompt
        assert "ዋጋ፦" in prompt


def test_closing_in_the_middle_puts_back_and_leaves_nothing(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit("monitor", rules=[("Has the test email arrived", "x")])
    assert done.code == 1
    assert "closed_by_the_founder" in done.lines[0]
    assert (world.checks, world.policies, world.channels) == ({}, {}, {})
    assert "3 / 7" not in done.text
    _nothing_left_behind(phone)


def test_an_empty_answer_decides_nothing(world: GoogleAndTheServer, phone: Phone) -> None:
    answers = iter(["", ""])
    done = phone.visit(rules=[("Shall I do this now", lambda _: next(answers, "n"))])
    assert done.code == 0
    assert done.text.count("Shall I do this now") == len(ALL_STEPS) + 2
    assert len(world.calls) == 2


def test_on_a_real_terminal_nothing_hidden_is_shown(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit("monitor", "key", "secrets", terminal=True)
    assert done.code == 0, done.text
    assert EMAIL in phone.echoed  # an ordinary answer is seen while it is typed
    _no_secret_in(phone.echoed)
    _no_secret_in(done.text)
    # Of the four groups typed from the paper nothing is seen either.
    assert not [x for x in phone.echoed.split() if re.fullmatch("[0-9A-F]{4}", x)]


def test_a_phone_that_loses_the_connection_leaves_nothing_half_done(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    def gone(_: str) -> str:
        os.kill(phone.pid, signal.SIGHUP)
        time.sleep(0.5)
        return ""

    done = phone.visit("monitor", rules=[("Has the test email arrived", gone)])
    assert "closed_by_the_founder" in done.lines[0]
    assert (world.checks, world.policies, world.channels) == ({}, {}, {})
    _nothing_left_behind(phone)


@pytest.mark.parametrize("while_it", ["whoami", "email-test", "compose up"])
@pytest.mark.parametrize("starts", [True, False])
def test_the_server_ends_what_it_began_when_the_phone_is_gone(
    world: GoogleAndTheServer, phone: Phone, while_it: str, starts: bool
) -> None:
    world.api_starts = starts

    def gone(call: str) -> None:
        if while_it in call.replace("-f ", "").replace("--env-file ", ""):
            cut.append(call)
            with contextlib.suppress(ProcessLookupError):
                os.kill(phone.pid, signal.SIGHUP)

    cut: list[str] = []
    world.on_call = gone
    done = phone.visit("secrets")
    assert cut
    assert "closed_by_the_founder" in done.lines[0]
    for _ in range(100):
        if not world.asked:
            break
        time.sleep(0.1)
    assert world.running == ((NEW_TOKEN, NEW_PASSWORD) if starts else (OLD_TOKEN, OLD_PASSWORD))
    assert f"MARKX_TELEGRAM_BOT_TOKEN={world.running[0]}\n" in world.env_file()
    assert f"MARKX_EMAIL_SMTP_PASSWORD='{world.running[1]}'\n" in world.env_file()
    _nothing_left_behind(phone)


# -- every call failing once ------------------------------------------------------------------


@dataclass
class State:
    roles: frozenset[tuple[str, str]]
    checks: int
    policies: int
    channels: int
    secrets: int
    env: str
    keys: list[str]
    running: tuple[str, str]


def _state(world: GoogleAndTheServer) -> State:
    return State(frozenset(world.roles), len(world.checks), len(world.policies),
                 len(world.channels), len(world.secrets), world.env_file(),
                 world.keys_on_the_server(), world.running)  # fmt: skip


def _a_fresh_world(tmp: Path) -> tuple[GoogleAndTheServer, Phone]:
    tmp.mkdir()
    made = GoogleAndTheServer(tmp / "world", _python_of_cloud_shell())
    made.make_the_server(
        recovery_key=KEY,
        public_key=crypto.encode_recipient(KEYS.recovery.recipient).strip(),
        signer=SIGNER,
    )
    (tmp / "home").mkdir()
    return made, Phone(made, tmp / "home")


@pytest.mark.parametrize("how", ["refused", "lost"])
@pytest.mark.parametrize("step", STEPS)
def test_every_call_of_every_step_fails_once(tmp_path: Path, step: str, how: str) -> None:
    good, phone = _a_fresh_world(tmp_path / "good")
    try:
        assert phone.visit(step).code == 0
    finally:
        good.stop()
    calls = good.calls
    assert len(calls) > 5
    # The first two calls open the visit itself. Each world is on its own, so they run side by side.
    with ThreadPoolExecutor(max_workers=4) as side_by_side:
        tried = [side_by_side.submit(_one_call_fails, tmp_path / f"{index}", step, how, index)
                 for index in range(2, len(calls))]  # fmt: skip
        for one in tried:
            one.result()


def _one_call_fails(folder: Path, step: str, how: str, index: int) -> None:
    world, phone = _a_fresh_world(folder)
    try:
        before = _state(world)
        world.fail_at, world.fail_how = index, how
        done = phone.visit(step)
        assert len(world.calls) > index, f"{step} {how} ended before call {index}:\n{done.text}"
        where = f"{step} {how} at {index}: {world.calls[index]}\n{done.text}"
        _no_secret_in(done.text)
        _nothing_left_behind_unless_said(phone, done, where)
        assert "7 / 7" in done.text, where  # the next steps are offered
        if done.code == 0:
            # Nothing that was asked for depended on this one call.
            assert world.calls[index] in _MAY_FAIL_UNSEEN, where
        else:
            assert len(done.lines) == 1, where
            assert done.lines[0].startswith(
                f"MARKX-VISIT step {STEPS.index(step) + 1} {step} | at:"
            )
            _put_back(world, before, step, how, where)
        world.fail_at = None
        again = phone.visit(step)
        where = f"{where}\n--- again ---\n{again.text}"
        assert again.code == 0, where
        _finished(world, step, where)
        _nothing_left_behind(phone)
    finally:
        world.stop()


# Calls whose failure stops nothing: which is said, or does not matter.
_MAY_FAIL_UNSEEN = {
    "docker compose -f --env-file run --rm --no-deps -T api python -m markx.ops.telegram_setup whoami",
    "docker compose -f --env-file exec -T api python -m markx.ops.telegram_setup webhook",
    "docker compose -f --env-file up -d --no-deps --no-build --wait api worker",  # tried again
    "server facts",  # asked once more, through the next way in
    "gcloud storage objects list",  # a real picture beside the proven test picture
    "gcloud services list",  # then the drill takes the key from the server
    "docker-here image ls --quiet --no-trunc",
    "docker-here image rm --force sha256:pulled",
}


def _nothing_left_behind_unless_said(phone: Phone, done: Visited, where: str) -> None:
    assert list((phone.home / "tmp").iterdir()) == [], where
    left = [n for n in phone.world.pictures if n.startswith("visit-check/")]
    # A picture whose upload was done but not answered cannot be known to be there.
    if left:
        assert phone.world.fail_how == "lost", where
        assert "add a test picture" in done.lines[0], where
        phone.world.pictures.clear()


def _put_back(world: GoogleAndTheServer, before: State, step: str, how: str, where: str) -> None:
    now = _state(world)
    if step == "pictures":
        proven = "remove the test picture" in where
        # The old role is back; the narrower one beside it stays, which takes nothing away.
        assert _everybody(world) in ({OLD}, {OLD, NEW}) or proven, where
    if step == "monitor":
        # An answer that was lost can leave one thing Google made and nobody knows the
        # name of; it carries MarkX's label, and the next visit uses or removes it.
        left = now.checks + now.policies + now.channels
        assert left <= (1 if how == "lost" else 0) or "remove a" in where, where
    if step == "key":
        assert now.keys == before.keys or "take-key-away" in where or "server facts" in where, where
        if now.keys != before.keys:
            assert world.secrets == STORED, where  # never lost
    if step == "secrets":
        old = (OLD_TOKEN, OLD_PASSWORD)
        assert world.running in (old, (NEW_TOKEN, NEW_PASSWORD), (OLD_TOKEN, NEW_PASSWORD),
                                 (NEW_TOKEN, OLD_PASSWORD)), where  # fmt: skip
        # What runs is what the file says, whatever failed.
        assert f"MARKX_TELEGRAM_BOT_TOKEN={world.running[0]}\n" in now.env, where
        assert f"MARKX_EMAIL_SMTP_PASSWORD='{world.running[1]}'\n" in now.env, where
        token = (world.server_root / "etc/markx/secrets/telegram-bot-token").read_text().strip()
        assert token == world.running[0], where


def _finished(world: GoogleAndTheServer, step: str, where: str) -> None:
    if step == "pictures":
        assert _everybody(world) == {NEW}, where
    if step == "monitor":
        assert (len(world.checks), len(world.policies), len(world.channels)) == (2, 2, 1), where
    if step == "key":
        assert world.secrets.keys() == STORED.keys(), where
        assert set(world.secrets[SECRET]) == {KEY}, where
        assert world.keys_on_the_server() == [], where
    if step == "drill":
        assert world.drills[-1]["passed"] is True, where
    if step == "secrets":
        assert world.running == (NEW_TOKEN, NEW_PASSWORD), where


# -- 1. the pictures --------------------------------------------------------------------------


def test_the_new_role_comes_before_the_old_one_goes(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    phone.visit("pictures")
    changes = [
        a for c, a in zip(world.calls, world.arguments, strict=True) if "iam-policy-binding" in c
    ]
    assert [
        [w for w in a if w.startswith(("add", "remove", "--role", "--member"))] for a in changes
    ] == [
        ["add-iam-policy-binding", "--member=allUsers", f"--role={NEW}"],
        ["remove-iam-policy-binding", "--member=allUsers", f"--role={OLD}"],
    ]


def test_a_picture_that_does_not_open_brings_the_old_role_back(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.picture_status = 403
    done = phone.visit("pictures")
    assert OLD in _everybody(world)
    assert "picture_does_not_open | picture 403" in done.lines[0]
    _nothing_left_behind(phone)


def test_the_old_role_comes_back_also_when_an_earlier_visit_had_taken_it(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.roles = [("allUsers", NEW)]
    world.picture_status = 403
    done = phone.visit("pictures")
    assert OLD in _everybody(world)
    assert "The old role is back" in done.text


def test_the_old_role_is_tried_again_until_it_is_back(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.picture_status = 403
    world.refuse = {f"add-iam-policy-binding gs://{PICTURES} --member=allUsers --role={OLD}": 3}
    done = phone.visit("pictures")
    assert OLD in _everybody(world)
    assert "NOT PUT BACK" not in done.text
    world.roles = [("allUsers", OLD)]
    world.refuse = {f"add-iam-policy-binding gs://{PICTURES} --member=allUsers --role={OLD}": 99}
    done = phone.visit("pictures")
    assert _everybody(world) == {NEW}  # never without any
    assert "NOT PUT BACK: THE OLD ROLE OF THE PICTURES STORE" in done.lines[-1]
    assert "Call your architect now" in done.text


def test_a_phone_that_goes_while_things_are_put_back_stops_nothing(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.picture_status = 403

    def gone(call: str) -> None:
        if call.endswith("add-iam-policy-binding") and world.calls.count(call) == 2:
            for name in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
                os.kill(phone.pid, name)

    world.on_call = gone
    done = phone.visit("pictures")
    assert OLD in _everybody(world)
    assert "picture_does_not_open" in done.lines[0]
    assert "1. pictures: አልተሳካም" in done.text
    _nothing_left_behind(phone)


def test_a_list_that_stays_open_is_said_and_the_wider_role_does_not_come_back(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.list_status = 200
    done = phone.visit("pictures")
    assert _everybody(world) == {NEW}
    assert "list_is_still_open" in done.lines[0]
    assert "The pictures open, but the list is still open too" in done.text
    _nothing_left_behind(phone)


def test_an_empty_store_is_proven_too(world: GoogleAndTheServer, phone: Phone) -> None:
    world.pictures.clear()
    assert phone.visit("pictures").code == 0
    assert _everybody(world) == {NEW}


# -- 2. the monitor ---------------------------------------------------------------------------


def test_a_test_email_that_never_arrives_leaves_no_monitor(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit("monitor", rules=[("Has the test email arrived", "n")])
    assert "the_test_email_did_not_arrive" in done.lines[0]
    assert EMAIL not in done.lines[0]
    assert (world.checks, world.policies, world.channels) == ({}, {}, {})


def test_another_address_takes_the_place_of_the_first(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    phone.visit("monitor")
    checks = dict(world.checks)
    done = phone.visit("monitor", rules=[("To which email address", "new.phone@example.com")])
    assert done.code == 0, done.text
    assert world.checks == checks
    assert [c["labels"]["email_address"] for c in world.channels.values()] == [
        "new.phone@example.com"
    ]
    assert len(world.policies) == 2


def test_no_monitor_for_a_site_that_does_not_answer(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.site_status = 502
    done = phone.visit("monitor")
    assert "the_site_does_not_answer | / 502" in done.lines[0]
    assert not world.enabled


def test_google_may_need_minutes_after_it_is_switched_on(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.not_yet = 5
    assert phone.visit("monitor").code == 0
    world.not_yet = 5
    assert phone.visit("key").code == 0


def test_the_alert_comes_after_the_second_failure_in_a_row(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    phone.visit("monitor")
    for policy in world.policies.values():
        condition = policy["conditions"][0]["conditionThreshold"]
        assert condition["duration"] == "600s"  # two rounds of 300 s
        assert condition["aggregations"][0]["crossSeriesReducer"] == "REDUCE_COUNT_FALSE"
        assert (condition["comparison"], condition["thresholdValue"]) == ("COMPARISON_GT", 1)
        assert ETHIOPIC.search(policy["documentation"]["content"])


# -- 3. the key -------------------------------------------------------------------------------


def test_the_key_stays_when_the_server_could_read_the_copy(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.server_reads = ""
    done = phone.visit("key")
    assert "the_server_can_read_the_copy" in done.lines[0]
    assert SECRET not in world.secrets
    assert len(world.keys_on_the_server()) == 1
    assert "Shall I show the key" not in done.text


@pytest.mark.parametrize(
    "role", ["roles/owner", "roles/secretmanager.secretAccessor", "projects/x/roles/own"]
)
def test_a_refusal_by_the_machines_settings_alone_proves_nothing_beside_such_a_role(
    world: GoogleAndTheServer, phone: Phone, role: str
) -> None:
    world.server_reads = "ACCESS_TOKEN_SCOPE_INSUFFICIENT"
    world.project_roles.append((f"serviceAccount:{ACCOUNT}", role))
    done = phone.visit("key")
    assert "the_servers_account_has_a_role_that_reads_it" in done.lines[0]
    assert SECRET not in world.secrets
    assert len(world.keys_on_the_server()) == 1


def test_a_wrong_paper_keeps_the_key_on_the_server(world: GoogleAndTheServer, phone: Phone) -> None:
    done = phone.visit("key", rules=[("Type group", "0000")])
    assert done.code == 0
    assert "The key stays on the server" in done.text
    assert "Both places are proven" not in done.text
    assert len(world.keys_on_the_server()) == 1
    assert world.secrets == STORED


def test_the_key_is_shown_only_after_a_yes_and_goes_only_after_another(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit("key", rules=[("Shall I show the key", "n"), ("on paper already", "n")])
    assert "group 1 of 17" not in done.text
    assert len(world.keys_on_the_server()) == 1
    done = phone.visit("key", rules=[("take the key off the server now", "n")])
    assert "group 16 of 17" in done.text
    assert len(world.keys_on_the_server()) == 1
    # The page it stood on is wiped, and is not the page that can be scrolled back.
    assert done.text.count("\x1b[?1049h") == done.text.count("\x1b[2J\x1b[3J\x1b[H\x1b[?1049l") == 1
    # On paper already: no second look is needed, only the groups.
    paper = dict(phone.paper)
    done = phone.visit("key", rules=[
        ("Shall I show the key", "n"), ("on paper already", "y"),
        ("Type group", lambda q: paper[int(re.findall(r"Type group (\d+)", q)[-1])].lower())])  # fmt: skip
    assert "group 1 of 17" not in done.text
    assert world.keys_on_the_server() == []


def test_another_key_that_lies_there_now_is_not_taken_away(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    path = world.server_root / "root/markx-recovery/recovery-20261202T101112Z.key"
    other = crypto.encode_recovery(crypto.generate_keys().recovery)

    def swap(_: str) -> str:
        path.write_text(other)
        return "y"

    done = phone.visit("key", rules=[("take the key off the server now", swap)])
    assert "server_another_key_lies_here" in done.lines[0]
    assert path.read_text() == other


def test_the_paper_makes_the_key_file_again(
    world: GoogleAndTheServer, phone: Phone, tmp_path: Path
) -> None:
    phone.visit("key")
    target = tmp_path / "recovery.key"
    typed = "\n".join(phone.paper[n].lower() for n in range(1, 18)) + "\n"
    done = subprocess.run([world.python, str(VISIT), "paper-to-key", str(target)],
                          input=typed, capture_output=True, text=True, check=False)  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert target.read_text().strip() == KEY
    assert target.stat().st_mode & 0o777 == 0o600
    assert crypto.load_recovery(target).key_id == KEYS.recovery.key_id
    # One sign that is wrong on the paper is noticed, also years later.
    wrong = ("0" if typed[0] != "0" else "1") + typed[1:]
    again = subprocess.run([world.python, str(VISIT), "paper-to-key", str(tmp_path / "other")],
                           input=wrong, capture_output=True, text=True, check=False)  # fmt: skip
    assert again.returncode == 1
    assert "One sign is wrong" in again.stdout
    assert not (tmp_path / "other").exists()


def test_a_quick_second_enter_skips_no_group_and_b_goes_back(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    once = {5: "b"}  # at the fifth group: back to the fourth, once

    def write_down(question: str) -> str:
        number = int(re.findall(r"group (\d+) of 17", question)[-1])
        seen.append(number)
        phone.paper[number] = re.findall(r"^([0-9A-F]{4})$", question, re.M)[-1]
        return once.pop(number, "") or "\n"  # Enter, and Enter again

    seen: list[int] = []
    phone.paper = {}
    done = phone.visit(
        "key", terminal=True,
        rules=[("Write it on paper", write_down),
               ("Type group", lambda q: phone.paper[int(re.findall(r"Type group (\d+)", q)[-1])])],
    )  # fmt: skip
    assert seen == [1, 2, 3, 4, 5, 4, 5, *range(6, 18)]
    assert done.code == 0
    assert world.keys_on_the_server() == []


def test_a_wrong_paper_when_no_key_is_on_the_server_is_no_success(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    phone.visit("key")
    done = phone.visit("key", rules=[("Type group", "0000")])
    assert done.code == 1
    assert "The only good copy of the key is in Secret Manager now" in done.text
    assert "stays on the server" not in done.text


def test_a_restore_needs_nothing_that_is_only_on_the_server(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit("key")
    assert world.secrets == STORED
    assert f"\n{SIGNER}\n" in done.text  # not secret: for the architect, too
    for path in (world.server_root / "root/markx-recovery").iterdir():
        path.unlink()
    assert "The key comes from: Secret Manager" in (done := phone.visit("drill")).text
    assert done.code == 0


# -- 4. the drill -----------------------------------------------------------------------------


def test_the_drill_proves_the_copy_in_secret_manager_when_there_is_one(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    assert "The key comes from: markx-server" in phone.visit("drill").text
    phone.visit("key")
    assert "The key comes from: Secret Manager" in phone.visit("drill").text


def test_a_failed_drill_is_entered_as_failed(world: GoogleAndTheServer, phone: Phone) -> None:
    done = phone.visit("drill", environ={"MARKX_FAIL_DRILL": "failed"})
    assert "the_drill_failed | DRILL FAILED: made up" in done.lines[0]
    assert [d["passed"] for d in world.drills] == [False]
    _nothing_left_behind(phone)


def test_a_drill_that_did_not_run_is_not_entered(world: GoogleAndTheServer, phone: Phone) -> None:
    done = phone.visit("drill", environ={"MARKX_FAIL_DRILL": "no report"})
    assert "the_drill_did_not_run | backup settings refused: made up" in done.lines[0]
    assert world.drills == []
    _nothing_left_behind(phone)


# -- 5. the secrets ---------------------------------------------------------------------------


def test_an_empty_answer_keeps_the_old_secret(world: GoogleAndTheServer, phone: Phone) -> None:
    before = world.env_file()
    done = phone.visit("secrets", rules=[("new token", ""), ("new app password", "")])
    assert "the old ones stay" in done.text
    assert world.env_file() == before
    assert "server new-secrets" not in world.calls
    done = phone.visit("secrets", rules=[("new token", "")])
    assert done.code == 0
    assert world.running == (OLD_TOKEN, NEW_PASSWORD)


def test_a_token_telegram_refuses_goes_and_the_good_password_stays(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    del world.bots[NEW_TOKEN]
    done = phone.visit("secrets")
    assert world.running == (OLD_TOKEN, NEW_PASSWORD)
    assert (
        "new_secrets_not_all_taken | bot: telegram: FAILED: telegram_refused:401" in done.lines[0]
    )
    _no_secret_in(done.text)


def test_the_token_of_another_bot_is_refused(world: GoogleAndTheServer, phone: Phone) -> None:
    done = phone.visit("secrets", rules=[("new token", OTHER_BOTS_TOKEN), ("new app password", "")])
    assert f"it is the token of @AnotherBot, not of @{BRAND}TestBot" in done.lines[0]
    assert world.running == (OLD_TOKEN, OLD_PASSWORD)
    assert OTHER_BOTS_TOKEN not in done.text


def test_a_password_the_mail_server_refuses_brings_the_old_one_back(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    before = world.env_file()
    world.app_passwords = {OLD_PASSWORD}
    done = phone.visit("secrets", rules=[("new token", "")])
    assert "NOT SENT: the mail server does not accept the mailbox" in done.lines[0]
    assert world.env_file() == before
    assert "docker compose up" not in " ".join(world.calls)


def test_when_the_site_does_not_start_with_them_both_old_secrets_come_back(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    before = world.env_file()
    world.api_starts = False
    done = phone.visit("secrets")
    assert "server_api_did_not_start" in done.lines[0]
    assert world.env_file() == before
    token = world.server_root / "etc/markx/secrets/telegram-bot-token"
    assert token.read_text().strip() == OLD_TOKEN
    _no_secret_in(done.text)


def test_a_site_that_does_not_start_again_is_said_loudly(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.api_starts = world.old_starts = False
    done = phone.visit("secrets")
    assert not world.is_running
    assert "server_the_site_is_not_running" in done.lines[0]
    assert "THE SITE IS NOT RUNNING" in done.text
    assert "ጣቢያው አሁን አይሠራም" in done.text
    assert "is put back." not in done.text


def test_a_telegram_that_is_silent_for_a_moment_is_asked_again(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.telegram_silent = 3
    assert phone.visit("secrets").code == 0
    assert world.running == (NEW_TOKEN, NEW_PASSWORD)


def test_an_address_telegram_refuses_brings_back_the_old_token_alone(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.webhook_fails = True
    done = phone.visit("secrets")
    assert world.running == (OLD_TOKEN, NEW_PASSWORD)
    assert "the old one: yes" in done.lines[0]
    # After "/revoke" the old one is dead: the new one stays, and it is said.
    del world.bots[OLD_TOKEN]
    done = phone.visit("secrets", rules=[("new app password", "")])
    assert world.running == (NEW_TOKEN, NEW_PASSWORD)
    assert "webhook: telegram: FAILED" in done.lines[0]
    assert "it is not proven that its messages reach the site" in done.text


def test_a_dead_token_that_comes_back_with_the_rest_is_said(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.api_starts = False
    del world.bots[OLD_TOKEN]
    done = phone.visit("secrets")
    assert world.running == (OLD_TOKEN, OLD_PASSWORD)
    assert "server_the_old_bot_token_does_not_answer | api_did_not_start" in done.lines[0]
    assert "signing in with Telegram may not work" in done.text


def test_a_telegram_that_stays_silent_is_said_too(world: GoogleAndTheServer, phone: Phone) -> None:
    world.telegram_silent = 99
    done = phone.visit("secrets", rules=[("new app password", "")])
    assert world.running == (OLD_TOKEN, OLD_PASSWORD)
    assert "If you sent /revoke to @BotFather" in done.text


def test_a_dead_old_token_is_not_called_all_right(world: GoogleAndTheServer, phone: Phone) -> None:
    world.bots.clear()
    done = phone.visit("secrets", rules=[("new app password", "")])
    assert "Telegram no longer takes the old one either" in done.text
    assert "the old one: no" in done.lines[0]


def test_two_changes_never_run_at_once_and_none_while_a_deployment_is_halted(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    config = world.server_root / "etc/markx"
    before = world.env_file()
    handle = os.open(config, os.O_RDONLY)
    fcntl.flock(handle, fcntl.LOCK_EX)
    done = phone.visit("secrets")
    os.close(handle)
    assert "server_still_busy" in done.lines[0]
    (config / "deploy-halted").write_text("x")
    done = phone.visit("secrets")
    assert "server_a_deployment_is_halted" in done.lines[0]
    assert world.env_file() == before
    assert not [c for c in world.calls if c.startswith("docker compose")]


def test_the_rest_of_the_settings_keeps_its_place_and_its_mode(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    before = world.env_file()
    phone.visit("secrets")
    expected = before.replace(OLD_TOKEN, NEW_TOKEN).replace(OLD_PASSWORD, NEW_PASSWORD)
    assert world.env_file() == expected
    assert (world.server_root / "etc/markx/api.env").stat().st_mode & 0o777 == 0o600


def test_what_is_typed_wrongly_is_asked_again(world: GoogleAndTheServer, phone: Phone) -> None:
    tokens, passwords = (
        iter(["hello", NEW_TOKEN]),
        iter(["MyRealPassword1!", "newn ewne wnew newn"]),
    )
    done = phone.visit("secrets", rules=[
        ("new token of", lambda _: next(tokens)), ("new app password of", lambda _: next(passwords))])  # fmt: skip
    assert done.code == 0, done.text
    assert world.running == (NEW_TOKEN, NEW_PASSWORD)
    assert "Never type the mailbox's own password" in done.text
    assert "MyRealPassword1!" not in done.text


# -- the way to it ----------------------------------------------------------------------------


def test_a_closed_door_is_passed_through_googles_own_tunnel(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.port_22_open = False
    assert phone.visit("key").code == 0


def test_os_login_gets_a_key_without_an_end(world: GoogleAndTheServer, phone: Phone) -> None:
    world.os_login = True
    assert phone.visit("key").code == 0


def test_the_copy_of_the_code_goes_when_the_visit_ends(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    clone = phone.home / "markx-visit"
    (clone / "infra/production").mkdir(parents=True)
    (clone / ".git").mkdir()
    for name in ("google_visit.py", "google_visit_server.py"):
        (clone / "infra/production" / name).write_bytes((VISIT.parent / name).read_bytes())
    done = subprocess.run(
        [world.python, str(clone / "infra/production/google_visit.py")], input="n\n" * 5 + "\n",
        capture_output=True, text=True, check=False, timeout=60,
        env={"PATH": f"{world.bin}:/usr/bin:/bin", "HOME": str(phone.home), "LANG": "C.UTF-8"},
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert not clone.exists()


LINE = (
    'cd ~ && echo "አንድ አፍታ / one moment" && rm -rf markx-visit '
    "&& until curl -fsS --fail-early -m 10 --create-dirs --output-dir markx-visit --remote-name-all "
    "https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main/"
    '{infra/production/google_visit{,_server}.py,brand/name.json}; do echo "አሁንም እየሞከርኩ ነው / still trying"; sleep 2; done '
    "&& python3 markx-visit/google_visit.py"
)


def test_the_pasted_line_is_the_same_in_the_runbook_and_in_the_script() -> None:
    runbook = RUNBOOK.read_text(encoding="utf-8")
    assert runbook.count(f"\n{LINE}\n") == 2  # in Amharic and in English
    assert "git clone" not in runbook
    told = VISIT.read_text(encoding="utf-8").split('"""')[1].replace("\\\\\n", " ")
    assert LINE in " ".join(told.split())


def test_it_names_the_places_the_launch_made() -> None:
    launch = (ROOT / "infra/production/launch.sh").read_text(encoding="utf-8")
    deployment = (ROOT / "docs/DEPLOYMENT.md").read_text(encoding="utf-8")
    for name in (
        PICTURES,
        BACKUPS,
        "project-4a51597a-225e-4707-8f3",
        "europe-west3-a",
        "markx-server",
    ):
        assert name in VISIT.read_text(encoding="utf-8").replace("{PROJECT_NUMBER}", "284929371615")
        assert name in deployment
    assert '"$recovery_dir/recovery-$stamp.key"' in launch
    assert json.dumps("uv==0.11.32") in VISIT.read_text(encoding="utf-8")
    assert "uv==0.11.32" in (ROOT / "apps/api/Dockerfile").read_text(encoding="utf-8")
