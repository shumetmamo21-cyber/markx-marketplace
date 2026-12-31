"""Email on a real server (D-122), against a stand-in for `docker`:

- `deploy.sh email-test ADDRESS` sends one test email from a container of its
  own, so with the settings that are in api.env now, and passes only when the
  mail server took it;
- the four secret settings are named in api.env.example, empty and commented
  out, and nowhere in the repository's own configuration do their values stand;
- the command in docs/DEPLOYMENT.md that writes them into api.env does so, and
  touches nothing else in the file.

The real email-test, against a mail server that takes mail only encrypted and
signed in, runs in infra/production/rehearsal/rehearse.sh.
"""

from __future__ import annotations

import os
import pty
import re
import select
import subprocess
import termios
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from markx.core.config import Config

ROOT = Path(__file__).resolve().parents[4]
PRODUCTION = ROOT / "infra" / "production"
DEPLOY = PRODUCTION / "deploy.sh"
SETTINGS = ("MARKX_EMAIL_ADDRESS", "MARKX_EMAIL_SMTP_SERVER",
            "MARKX_EMAIL_SMTP_PORT", "MARKX_EMAIL_SMTP_PASSWORD")  # fmt: skip
READER = "founder@example.com"

FAKE_DOCKER = r"""#!/usr/bin/env bash
# A stand-in for docker (tests/deployment/test_d122_email_on_the_server.py).
printf '%s|%s\n' "${MARKX_RELEASE:-}" "$*" >> "$FAKE_LOG"
case " $* " in
  *" markx.ops.email_test "*) echo "$FAKE_SAYS"; exit "$FAKE_EXIT" ;;
esac
exit 0
"""


@dataclass
class Server:
    root: Path
    env: dict[str, str]

    @property
    def docker(self) -> list[str]:
        path = self.root / "docker.log"
        return path.read_text().splitlines() if path.exists() else []

    def deploy_sh(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(DEPLOY), *args], env={**self.env, **env},
                              capture_output=True, text=True, timeout=60, check=False)  # fmt: skip


@pytest.fixture
def server(tmp_path: Path) -> Server:
    bin_dir, config, tls = tmp_path / "bin", tmp_path / "etc", tmp_path / "tls"
    for directory in (bin_dir, config, tls):
        directory.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    compose_env = config / "compose.env"
    compose_env.write_text(
        f"MARKX_ENV=local\nMARKX_CONFIG_DIR={config}\nMARKX_TLS_DIR={tls}\n"
        f"MARKX_BACKUP_HOST_DIR={tmp_path / 'backups'}\n"
    )
    (config / "releases.log").write_text("2026-12-21T10:00:00Z deploy rel1\n")
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
        "MARKX_COMPOSE_ENV": str(compose_env), "MARKX_DEPLOY_REHEARSAL": "1",
        "FAKE_LOG": str(tmp_path / "docker.log"),
        "FAKE_SAYS": "SENT: the mail server took the test email.", "FAKE_EXIT": "0",
    }  # fmt: skip
    return Server(tmp_path, env)


def test_the_test_email_goes_out_from_a_container_of_its_own(server: Server) -> None:
    """Not `exec` in the running worker: that one still has the settings it was
    started with, and the test is for the ones just written into api.env."""
    result = server.deploy_sh("email-test", READER)
    assert result.returncode == 0, result.stderr
    (call,) = server.docker
    release, _, command = call.partition("|")
    assert release == "rel1"  # the release that is running
    assert " run --rm --no-deps -T worker python -m markx.ops.email_test " in command
    assert command.endswith(f" {READER}")
    assert "SENT: the mail server took the test email." in result.stdout
    # The mail server's yes is not the proof: the inbox is.
    assert "email-test: PASSED. Confirm in that inbox" in result.stdout


def test_it_fails_when_the_mail_server_did_not_take_it(server: Server) -> None:
    result = server.deploy_sh(
        "email-test", READER, FAKE_EXIT="1", FAKE_SAYS="NOT SENT: email is OFF on this server."
    )
    assert result.returncode != 0
    assert "NOT SENT: email is OFF on this server." in result.stdout  # what to do, in words
    assert "email-test: FAILED. What to do is said above" in result.stderr
    assert "PASSED" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "arguments",
    [(), ("",), ("abebe",), ("@example.com",), ("abebe@",), ("--help",), ("-x@example.com",),
     (READER, "second@example.com")],
)  # fmt: skip
def test_without_one_address_it_says_what_it_needs_and_runs_nothing(
    server: Server, arguments: tuple[str, ...]
) -> None:
    result = server.deploy_sh("email-test", *arguments)
    assert result.returncode != 0
    assert "email-test ADDRESS: one email address whose inbox you can read" in result.stderr
    assert server.docker == []


def test_before_the_first_release_there_is_nothing_to_test_with(server: Server) -> None:
    (server.root / "etc" / "releases.log").unlink()
    result = server.deploy_sh("email-test", READER)
    assert result.returncode != 0
    assert "no release deployed yet" in result.stderr
    assert server.docker == []


def test_the_commands_are_listed_with_this_one_among_them(server: Server) -> None:
    result = server.deploy_sh("no-such-command")
    assert result.returncode == 2
    assert "infra/production/deploy.sh email-test ADDRESS" in result.stdout
    # The list still ends where it ended before this line was added.
    assert result.stdout.rstrip().endswith("So: the automatic return checks the")


# -- where the four settings live --------------------------------------------------------------


def test_the_example_names_the_four_settings_and_gives_none_of_their_values() -> None:
    """The mailbox, its server, its port and its password are the server's own
    (the founder's rule): the example shows the names, and no value."""
    lines = (PRODUCTION / "env" / "api.env.example").read_text().splitlines()
    # D-197: a service that sends for a domain may have a name of its own to sign in with.
    every = {*SETTINGS, "MARKX_EMAIL_SMTP_USER"}
    for name in every:
        assert [line for line in lines if name in line and "=" in line] == [f"# {name}="]
    # They are exactly the settings the application reads.
    fields = {f"MARKX_{field.upper()}" for field in Config.model_fields}
    assert every == {
        name for name in fields if re.match(r"MARKX_EMAIL_(ADDRESS|SMTP_)", name)
    }
    # And nothing else of what is deployed or built holds one of them.
    value = re.compile(
        r"^\s*(?:-\s*|export\s+)?(MARKX_EMAIL_(?:ADDRESS|SMTP_\w+))\s*[=:]\s*(\S.*)$", re.M
    )
    for path in [*PRODUCTION.rglob("*"), *(ROOT / "infra" / "compose").glob("*")]:
        if path.is_file() and path.name != "rehearse.sh":
            for name, given in value.findall(path.read_text(errors="replace")):
                assert given == f"${{{name}:-}}", f"{path.name} gives {name}"


def _the_guides_command(words: str) -> str:
    guide = (ROOT / "docs" / "DEPLOYMENT.md").read_text()
    section = guide.split("### Email, before the domain exists", 1)[1].split("\n### ", 1)[0]
    commands = re.findall(r"```bash\n(.*?)\n```", section, re.S)
    (command,) = [c for c in commands if words in c]
    return str(command)


def _on_a_file_of_the_tests_own(settings: Path) -> str:
    command = _the_guides_command("MARKX_EMAIL_SMTP_PASSWORD")
    assert command.count("/etc/markx/api.env") == 1
    return command.removeprefix("sudo ").replace("/etc/markx/api.env", str(settings))


def _run_the_guides_command(settings: Path, *answers: str) -> subprocess.CompletedProcess[str]:
    command = _on_a_file_of_the_tests_own(settings)
    return subprocess.run(["bash", "-c", command], input="\n".join(answers) + "\n",
                          capture_output=True, text=True, timeout=30, check=False)  # fmt: skip


@pytest.mark.parametrize(
    "before",
    [
        "MARKX_SECRET_KEY=keep-me\nMARKX_LOG_LEVEL=INFO\n",
        "MARKX_SECRET_KEY=keep-me\nMARKX_LOG_LEVEL=INFO",  # no end of line at the end
        # Run a second time: the older four are replaced, not doubled.
        "MARKX_SECRET_KEY=keep-me\nMARKX_EMAIL_ADDRESS=old@example.com\nMARKX_EMAIL_SMTP_SERVER=old\n"
        "MARKX_EMAIL_SMTP_PORT=465\nMARKX_EMAIL_SMTP_PASSWORD=old\nMARKX_LOG_LEVEL=INFO\n",
    ],
)
def test_the_guides_command_writes_the_four_settings_and_nothing_else(
    tmp_path: Path, before: str
) -> None:
    """Exactly what the architect copies, on a file of this test's own."""
    settings = tmp_path / "api.env"
    settings.write_text(before)
    settings.chmod(0o600)
    done = _run_the_guides_command(
        settings, "  notify@example.com ", "mail.example.com", "587", "abcd efgh ijkl mnop"
    )
    assert done.returncode == 0, done.stderr
    assert settings.read_text().splitlines() == [
        "MARKX_SECRET_KEY=keep-me", "MARKX_LOG_LEVEL=INFO",
        "MARKX_EMAIL_ADDRESS='notify@example.com'", "MARKX_EMAIL_SMTP_SERVER='mail.example.com'",
        "MARKX_EMAIL_SMTP_PORT='587'", "MARKX_EMAIL_SMTP_PASSWORD='abcd efgh ijkl mnop'",
    ]  # fmt: skip
    assert settings.stat().st_mode & 0o777 == 0o600
    assert "abcd" not in done.stdout + done.stderr  # the password is never shown


def test_the_guides_command_hides_the_password_while_it_is_typed(tmp_path: Path) -> None:
    """At a terminal, as the architect uses it: a terminal shows what is typed
    there unless a program asks it not to."""
    settings = tmp_path / "api.env"
    settings.write_text("")
    answers = ("notify@example.com", "mail.example.com", "587", "abcd efgh ijkl mnop")
    keyboard, terminal = pty.openpty()
    screen = ""

    def shows_what_is_typed() -> bool:
        return bool(termios.tcgetattr(keyboard)[3] & termios.ECHO)

    try:
        with subprocess.Popen(
            ["bash", "-c", _on_a_file_of_the_tests_own(settings)],
            stdin=terminal, stdout=terminal, stderr=terminal,
        ) as asking:  # fmt: skip
            until = time.monotonic() + 20
            for name, answer in zip(SETTINGS, answers, strict=True):
                while f"{name}: " not in screen:
                    assert time.monotonic() < until, screen
                    if select.select([keyboard], [], [], 0.1)[0]:
                        screen += os.read(keyboard, 4096).decode()
                # The moment between the question and the hiding is bash's own.
                soon = time.monotonic() + 2
                while name.endswith("PASSWORD") and shows_what_is_typed():
                    if time.monotonic() > soon:
                        break
                    time.sleep(0.01)
                os.write(keyboard, answer.encode() + b"\n")
            assert asking.wait(timeout=20) == 0
            while select.select([keyboard], [], [], 0.2)[0]:
                screen += os.read(keyboard, 4096).decode()
    finally:
        os.close(keyboard)
        os.close(terminal)
    for shown in answers[:3]:
        assert shown in screen
    assert "abcd" not in screen
    assert "The four settings are in" in screen
    assert settings.read_text().splitlines()[-1] == f"{SETTINGS[-1]}='{answers[-1]}'"


def test_the_guides_command_keeps_a_password_whole_or_asks_again(tmp_path: Path) -> None:
    """In single quotes Docker Compose changes nothing in a value; without them
    `$` begins a variable and ` #` a comment. What single quotes cannot hold,
    the command does not take, and an empty answer switches email off."""
    settings = tmp_path / "api.env"
    settings.write_text("")
    first = ("notify@example.com", "mail.example.com", "465")
    done = _run_the_guides_command(settings, *first, 'pa$sword1X #and "more"')
    assert done.returncode == 0, done.stderr
    password = settings.read_text().splitlines()[-1]
    assert password == """MARKX_EMAIL_SMTP_PASSWORD='pa$sword1X #and "more"'"""
    done = _run_the_guides_command(settings, *first, "it's", "ends with\\", "all right")
    assert done.stdout.count("It cannot hold ' or \\ here. Once more.") == 2
    assert settings.read_text().splitlines()[-1] == "MARKX_EMAIL_SMTP_PASSWORD='all right'"
    _run_the_guides_command(settings, *first, "")
    assert settings.read_text().splitlines()[-1] == "MARKX_EMAIL_SMTP_PASSWORD=''"
    assert len(settings.read_text().splitlines()) == 4


@pytest.mark.parametrize("answered", [0, 1, 2, 3])
def test_the_guides_command_changes_nothing_when_it_is_stopped_halfway(
    tmp_path: Path, answered: int
) -> None:
    """A connection that breaks after some answers must not leave the new
    mailbox beside the old password: it writes only after the last answer."""
    before = (
        "MARKX_SECRET_KEY=keep-me\nMARKX_EMAIL_ADDRESS='old@example.com'\n"
        "MARKX_EMAIL_SMTP_SERVER='old.example.com'\nMARKX_EMAIL_SMTP_PORT='465'\n"
        "MARKX_EMAIL_SMTP_PASSWORD='old'"  # no end of line at the end either
    )
    settings = tmp_path / "api.env"
    settings.write_text(before)
    answers = ("notify@example.com", "mail.example.com", "587")[:answered]
    done = subprocess.run(["bash", "-c", _on_a_file_of_the_tests_own(settings)],
                          input="".join(f"{answer}\n" for answer in answers),
                          capture_output=True, text=True, timeout=30, check=False)  # fmt: skip
    assert done.returncode == 1
    assert "The four settings are in" not in done.stdout
    assert settings.read_text() == before


def test_the_container_that_sends_reads_api_env_and_reaches_the_internet() -> None:
    compose = yaml.safe_load((PRODUCTION / "compose.yaml").read_text())
    worker = compose["services"]["worker"]
    files = worker["env_file"] if isinstance(worker["env_file"], list) else [worker["env_file"]]
    paths = [entry["path"] if isinstance(entry, dict) else entry for entry in files]
    assert any(path.endswith("/api.env") for path in paths)
    assert "egress" in worker["networks"]
    # Said in the guide, with the command that proves it.
    guide = (ROOT / "docs" / "DEPLOYMENT.md").read_text()
    for name in SETTINGS:
        assert f"| `{name}` |" in guide
    test_email = _the_guides_command("deploy.sh email-test")
    assert test_email.startswith("sudo MARKX_COMPOSE_ENV=/etc/markx/compose.env ")
    assert test_email.endswith("/infra/production/deploy.sh email-test name@example.com")
