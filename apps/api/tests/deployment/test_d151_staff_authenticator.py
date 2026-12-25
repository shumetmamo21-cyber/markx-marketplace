"""`deploy.sh staff-authenticator` (D-151, D-158): asks through the terminal, or through a pipe
where there is none, in a container of the release that runs. What it asks and makes is tested
in tests/api/test_d151_staff_change_their_own_keys.py and test_d158_a_forgotten_staff_password.py."""

from __future__ import annotations

import os
import pty
import subprocess

from tests.deployment.test_d105_scripts import DEPLOY, Server, server  # noqa: F401  (a fixture)


def _in_a_terminal(server: Server, *words: str) -> int:  # noqa: F811
    ours, theirs = pty.openpty()
    try:
        return subprocess.run(["bash", str(DEPLOY), *words], env=server.env, stdin=theirs,
                              stdout=theirs, stderr=subprocess.PIPE, timeout=60,
                              check=False).returncode  # fmt: skip
    finally:
        os.close(theirs)
        os.close(ours)


def test_through_a_pipe_it_asks_for_no_terminal(server: Server) -> None:  # noqa: F811
    done = server.deploy_sh("staff-authenticator")
    assert done.returncode == 0, done.stderr
    (run,) = [line for line in server.log if "staff_authenticator" in line]
    assert run.endswith(
        "run --rm --no-deps -T api python -m markx.teams.staff_authenticator --lang am"
    )


def test_the_command_runs_where_the_api_runs_with_the_terminals_own_answers(
    server: Server,  # noqa: F811
) -> None:
    for words, language in (
        (("staff-authenticator",), "am"),
        (("staff-authenticator", "en"), "en"),
    ):
        assert _in_a_terminal(server, *words) == 0
        (run,) = [line for line in server.log if "staff_authenticator" in line][-1:]
        assert run.endswith(
            f"run --rm --no-deps api python -m markx.teams.staff_authenticator --lang {language}"
        )
        assert " -T " not in run  # the answers are typed
    refused = server.deploy_sh("staff-authenticator", "fr")
    assert refused.returncode != 0
    (server.config / "releases.log").write_text("")
    nothing = server.deploy_sh("staff-authenticator")
    assert (nothing.returncode != 0, "no release deployed yet" in nothing.stderr) == (True, True)
