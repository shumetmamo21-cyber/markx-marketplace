"""D-198: "the machine is gone", from the founder's phone, against stand-ins for Google. What happens on
the new machine itself (`rescue.sh`) is in the production rehearsal. Every test fails on the code before
D-198."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from markx.backup import crypto
from tests.deployment.test_d152_google_visit import (
    ETHIOPIC,
    KEY,
    KEYS,
    SIGNER,
    STORED,
    _no_secret_in,
    _python_of_cloud_shell,
)
from tests.standins.google_visit import BACKUPS, PROJECT, GoogleAndTheServer

ROOT = Path(__file__).resolve().parents[4]
RESCUE = ROOT / "infra/production/google_rescue.py"
RUNBOOK = ROOT / "docs/runbooks/the-machine-is-gone.md"
SERVER, LOST = "markx-server", "markx-server-lost"
Answer = str | Callable[[str], str]


@pytest.fixture
def world(tmp_path: Path) -> Iterator[GoogleAndTheServer]:
    made = GoogleAndTheServer(tmp_path / "world", _python_of_cloud_shell())
    made.make_the_server(
        recovery_key=KEY,
        public_key=crypto.encode_recipient(KEYS.recovery.recipient).strip(),
        signer=SIGNER,
    )
    made.secrets = {name: list(versions) for name, versions in STORED.items()}
    made.numbers = {"markx-server-address": made.number}
    made.site_status = 502
    (tmp_path / "home" / "tmp").mkdir(parents=True)
    yield made
    made.stop()


def _go(world: GoogleAndTheServer, *first: tuple[str, Answer]) -> tuple[str, int, list[str]]:
    home = world.folder.parent / "home"
    rules: list[tuple[str, Answer]] = [
        *first,
        ("Shall I start the server again", "y"),
        ("Shall I do this", "y"),
        ("Shall I make the new server", "y"),
        ("Shall I go on all the same", "n"),
    ]
    process = subprocess.Popen(
        [world.python, str(RESCUE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, cwd=home,
        env={
            "PATH": f"{world.bin}:/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8",
            "TMPDIR": str(home / "tmp"), "NO_PROXY": "*", "no_proxy": "*", "MARKX_VISIT_TEST": "1",
            "MARKX_VISIT_TEST_SITE": f"{world.url}/site", "MARKX_VISIT_TEST_RESCUE": "RESCUE-STAND-IN",
        },
    )  # fmt: skip
    assert process.stdout is not None
    assert process.stdin is not None
    seen, newest, raw, prompts = "", "", b"", []
    while piece := os.read(process.stdout.fileno(), 65536):
        raw += piece
        text = raw.decode("utf-8", errors="ignore")
        newest += text[len(seen) :]
        seen = text
        if newest.endswith("> "):
            prompts.append(newest)
            answer = next((a for words, a in rules if re.search(words, newest)), None)
            assert answer is not None, newest[-500:]
            process.stdin.write((answer(newest) if callable(answer) else answer).encode() + b"\n")
            process.stdin.flush()
            newest = ""
    process.stdin.close()
    process.stdout.close()
    assert list((home / "tmp").iterdir()) == []  # neither the key nor anything else stays
    _no_secret_in(seen)
    return seen, process.wait(60), prompts


def _number_of(machine: dict[str, Any]) -> list[str]:
    return [way["natIP"] for way in machine["networkInterfaces"][0]["accessConfigs"]]


def test_a_new_server_at_the_same_number_gets_everything_back(world: GoogleAndTheServer) -> None:
    text, code, prompts = _go(world)
    assert code == 0, text
    new = world.machines[SERVER]
    assert _number_of(new) == [world.number]
    made = new["made_with"]
    assert (made["machine-type"], made["boot-disk-size"]) == ("e2-small", "30GB")
    assert made["image-family"] == "ubuntu-2404-lts-amd64"
    (given,) = world.brought_back
    assert (given["key"], given["signers"], given["bucket"]) == (KEY, [SIGNER], BACKUPS)
    assert (given["prefix"], given["at"]) == ("markx/production", "last")
    assert "the last order that is there: MX-7K3F9Q 2027-01-20 16:57:03" in text
    assert "nobody's business" not in text
    # The price stands before the yes, and everything is said in both languages.
    question = next(p for p in prompts if "Shall I make the new server" in p)
    assert "15.76" in question
    for prompt in prompts:
        assert ETHIOPIC.search(prompt), prompt
        assert re.search("[A-Za-z]{4}", prompt), prompt


def test_starting_it_again_is_tried_first_and_is_often_enough(world: GoogleAndTheServer) -> None:
    world.a_machine(status="TERMINATED")
    world.a_restart_helps = True
    text, code, _ = _go(world)
    assert code == 0, text
    assert "The site works again. Nothing is lost" in text
    assert list(world.machines) == [SERVER]
    assert world.brought_back == []


def test_an_old_server_that_does_not_come_back_is_put_away_and_never_deleted(
    world: GoogleAndTheServer,
) -> None:
    world.a_machine()
    text, code, _ = _go(world)
    assert code == 0, text
    old, new = world.machines[LOST], world.machines[SERVER]
    assert (old["status"], _number_of(old), _number_of(new)) == ("TERMINATED", [], [world.number])
    assert new["made_with"]["boot-disk-size"] == "40GB"  # as the old one had it
    assert not [c for c in world.calls if "delete" in c and "access-config" not in c]


def test_a_server_that_works_is_left_alone(world: GoogleAndTheServer) -> None:
    world.a_machine()
    world.site_status = 200
    text, code, _ = _go(world, ("make a new server\\?", "n"))
    assert code == 0, text
    assert "nothing is lost" in text
    assert (list(world.machines), world.brought_back) == ([SERVER], [])


@pytest.mark.parametrize("question", ["Shall I do this", "Shall I make the new server"])
def test_a_no_puts_everything_back_as_it_was(world: GoogleAndTheServer, question: str) -> None:
    world.a_machine()
    before = repr(world.machines)
    text, _, _ = _go(world, (question, "n"))
    assert repr(world.machines) == before, text
    assert world.brought_back == []


def test_the_key_may_come_from_the_paper(world: GoogleAndTheServer) -> None:
    from tests.deployment.test_d152_google_visit import SECRET

    del world.secrets[SECRET]
    raw = KEYS.recovery.private.private_bytes_raw().hex().upper()
    groups = [raw[i : i + 4] for i in range(0, 64, 4)]
    check = subprocess.run(
        [world.python, "-c", f"import google_visit; print(google_visit.check_group({groups!r}))"],
        cwd=RESCUE.parent, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    typed = iter([*groups[:3], "zz", "b", groups[2], *groups[3:], check])
    text, code, _ = _go(world, ("Type group|4 signs", lambda _: next(typed)))
    assert code == 0, text
    assert world.brought_back[0]["key"] == KEY


def test_a_wrong_paper_changes_nothing(world: GoogleAndTheServer) -> None:
    from tests.deployment.test_d152_google_visit import SECRET

    del world.secrets[SECRET]
    text, code, _ = _go(world, ("Type group", "0000"))
    assert code == 1
    assert "the_paper_is_wrong" in text
    assert world.machines == {}


def test_a_new_server_lets_nobody_in_at_first_and_a_lost_phone_goes_on(
    world: GoogleAndTheServer,
) -> None:
    world.not_yet_open = 5
    text, code, _ = _go(world)
    assert code == 0, text
    assert (
        world.machines[SERVER]["labels"] == {}
    )  # finished: from now on it is a server as any other
    # The phone was lost before the end. The line pasted once more: no second server is made.
    world.machines[SERVER]["labels"] = {"markx": "rescue"}
    world.site_status = 502
    text, code, _ = _go(world)
    assert code == 0, text
    assert "The new server is made already" in text
    assert sum("instances create" in call for call in world.calls) == 1


def test_it_helps_a_second_time(world: GoogleAndTheServer) -> None:
    """Months later the new server is lost too: it is the old one then."""
    assert _go(world)[1] == 0
    del world.machines[SERVER]["made_with"]
    world.site_status = 502
    text, code, _ = _go(world)
    assert code == 0, text
    assert "Shall I start the server again" in text
    assert set(world.machines) == {SERVER, LOST}
    assert _number_of(world.machines[SERVER]) == [world.number]
    assert len(world.brought_back) == 2


def test_closed_after_the_old_one_was_put_away_the_new_one_is_made_like_it(
    world: GoogleAndTheServer,
) -> None:
    kind = "https://www.googleapis.com/compute/v1/projects/x/zones/y/machineTypes/e2-standard-2"
    world.a_machine(
        LOST, status="TERMINATED", machineType=kind, disks=[{"boot": True, "diskSizeGb": "100"}],
        networkInterfaces=[{"accessConfigs": []}],
    )  # fmt: skip
    text, code, prompts = _go(world)
    assert code == 0, text
    made = world.machines[SERVER]["made_with"]
    assert (made["machine-type"], made["boot-disk-size"]) == ("e2-standard-2", "100GB")
    assert made["address"] == world.number
    assert "63.02" in next(p for p in prompts if "Shall I make the new server" in p)
    assert set(world.machines) == {SERVER, LOST}


def test_closed_before_its_number_was_taken_it_is_taken_now(world: GoogleAndTheServer) -> None:
    """The old one has its other name already, and still the number: the new one could not get it."""
    world.a_machine(LOST, status="TERMINATED")
    text, code, _ = _go(world)
    assert code == 0, text
    assert _number_of(world.machines[SERVER]) == [world.number]
    assert _number_of(world.machines[LOST]) == []


def test_a_new_server_that_lets_nobody_in_can_be_put_away_too(world: GoogleAndTheServer) -> None:
    world.a_machine(LOST, status="TERMINATED", networkInterfaces=[{"accessConfigs": []}])
    world.not_yet_open = 12
    text, code, prompts = _go(world, ("Shall I make another new server", "y"))
    assert code == 0, text
    assert set(world.machines) == {SERVER, LOST, f"{LOST}-2"}
    assert _number_of(world.machines[SERVER]) == [world.number]
    assert world.machines[SERVER]["labels"] == world.machines[f"{LOST}-2"]["labels"] == {}
    assert sum("Shall I make the new server" in p for p in prompts) == 2  # each with its price
    assert not [c for c in world.calls if "instances delete " in c]


def test_a_stopped_server_that_a_restart_does_not_help_is_put_away_at_once(
    world: GoogleAndTheServer,
) -> None:
    """It runs again when it is put away, and must be stopped first to get another name."""
    world.a_machine(status="TERMINATED")
    text, code, _ = _go(world)
    assert code == 0, text
    assert "The site still does not answer" in text
    assert set(world.machines) == {SERVER, LOST}


def _on_the_server(tmp_path: Path, *, docker: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    """What the new server is told, with programs of its own in place of those that change a machine."""
    import google_rescue

    programs, memory = tmp_path / "bin", tmp_path / "memory"
    programs.mkdir()
    for name, body in {
        "docker": docker, "apt-get": "exit 100", "mount": "exit 0", "mountpoint": "exit 1",
        "systemctl": "exit 0", "git": "exit 0", "setsid": 'shift 4; cat "$1" > "$SEEN"; sleep 0.2',
        "sleep": "exec /bin/sleep 0.2",
    }.items():  # fmt: skip
        (programs / name).write_text(f"#!/bin/bash\n{body}\n")
        (programs / name).chmod(0o755)
    script = google_rescue.ON_THE_SERVER.replace("/run/markx", str(memory / "markx"))
    script = script.replace("/var/log/markx", str(tmp_path / "log")).replace("/opt/markx", str(tmp_path / "opt"))  # fmt: skip
    memory.mkdir()
    done = subprocess.run(
        ["bash", "-c", script], input='{"key": "THE KEY"}', capture_output=True, text=True, check=False,
        env={"PATH": f"{programs}:{os.environ['PATH']}", "SEEN": str(tmp_path / "seen")}, timeout=60,
    )  # fmt: skip
    return done, memory


@pytest.mark.parametrize("ubuntu", ["answers", "does not answer"])
def test_the_key_never_stays_on_the_new_server(
    tmp_path: Path, ubuntu: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(RESCUE.parent))
    done, memory = _on_the_server(tmp_path, docker="exit 0" if ubuntu == "answers" else "exit 1")
    assert done.returncode == (0 if ubuntu == "answers" else 1), done.stderr
    assert [p for p in memory.rglob("*") if p.is_file() and "KEY" in p.read_text()] == []
    if ubuntu == "answers":
        assert (tmp_path / "seen").read_text() == '{"key": "THE KEY"}'


def test_a_certificate_that_has_expired_does_not_stop_a_new_machine(tmp_path: Path) -> None:
    """The copy of the settings has the certificate of the day on which it was made."""
    from tests.deployment.test_launch_script import _bash

    host = "abuvo.test"
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    (tmp_path / "tls").mkdir()
    (tmp_path / "tls/privkey.pem").write_text("a key")
    (tmp_path / "compose.env").write_text(f"MARKX_SITE_HOSTNAME={host}\n")

    def asked(left: timedelta) -> str:
        now = datetime.now(UTC)
        made = (
            x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(days=90)).not_valid_after(now + left)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), False)
            .sign(key, hashes.SHA256())
        )  # fmt: skip
        (tmp_path / "tls/fullchain.pem").write_bytes(made.public_bytes(serialization.Encoding.PEM))
        done = _bash(f"""
          tls_dir={tmp_path}/tls; config_dir={tmp_path}; compose_env={tmp_path}/compose.env
          base_host=1-2-3-4.sslip.io; host={host}; release=rel1; log_file={tmp_path}/log; : > "$log_file"
          MARKX_LAUNCH_SKIP_APT=1
          step() {{ :; }}
          run_deploy_sh() {{ echo "asked: $*"; }}
          deploy_and_certify
        """)
        assert done.returncode == 0, done.stderr
        return next(line for line in done.stdout.splitlines() if line.startswith("asked: "))

    assert asked(timedelta(days=-2)) == "asked: certificate temporary"
    assert asked(timedelta(days=60)) == "asked: deploy rel1"


def test_a_number_that_was_only_lent_is_said(world: GoogleAndTheServer) -> None:
    world.numbers = {}
    text, code, _ = _go(world)
    assert code == 0, text
    assert "was not yours for good" in text
    assert "address" not in world.machines[SERVER]["made_with"]


@pytest.mark.parametrize("how", ["refused", "lost"])
def test_every_call_fails_once_and_the_old_server_is_never_lost(tmp_path: Path, how: str) -> None:
    def fresh(name: str) -> GoogleAndTheServer:
        made = GoogleAndTheServer(tmp_path / name / "world", _python_of_cloud_shell())
        made.make_the_server(
            recovery_key=KEY,
            public_key=crypto.encode_recipient(KEYS.recovery.recipient).strip(),
            signer=SIGNER,
        )
        made.secrets = {n: list(v) for n, v in STORED.items()}
        made.numbers = {"markx-server-address": made.number}
        made.site_status = 502
        made.a_machine()
        (tmp_path / name / "home" / "tmp").mkdir(parents=True)
        return made

    good = fresh("good")
    assert _go(good)[1] == 0
    good.stop()
    calls = list(good.calls)

    def one_fails(index: int) -> None:
        world = fresh(str(index))
        world.fail_at, world.fail_how = index, how
        text, code, _ = _go(world)
        where = f"{how} at {index}: {calls[index]}\n{text}"
        # Whatever failed, one server has the number, or the old one is as it was.
        having = [n for n, m in world.machines.items() if world.number in _number_of(m)]
        assert having == [SERVER], where
        if code and LOST not in world.machines:
            assert "NOT PUT BACK" not in text, where
        world.fail_at = None
        text, code, _ = _go(world)
        assert code == 0, f"{where}\n--- again ---\n{text}"
        assert _number_of(world.machines[SERVER]) == [world.number], where
        world.stop()

    with ThreadPoolExecutor(max_workers=4) as side_by_side:
        for one in [side_by_side.submit(one_fails, i) for i in range(2, len(calls))]:
            one.result()


def test_the_pasted_line_is_the_one_in_the_runbook() -> None:
    line = next(x for x in RUNBOOK.read_text().splitlines() if x.startswith("cd ~ && "))
    assert "main/{infra/production/google_{visit{,_server},rescue}.py,brand/name.json}" in line
    assert line.endswith("python3 markx-visit/google_rescue.py")
    named = subprocess.run(
        ["bash", "-c", "echo {infra/production/google_{visit{,_server},rescue}.py,brand/name.json}"],
        capture_output=True, text=True, check=True,
    ).stdout.split()  # fmt: skip
    assert len(named) == 4
    assert all((ROOT / file).is_file() for file in named)
    assert PROJECT not in line
