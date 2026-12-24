"""`deploy.sh staff-authenticator` (D-151): asks through the terminal, in a container of the
release that runs, and is refused without one. What it asks and makes is tested in
tests/api/test_d151_staff_change_their_own_keys.py. It fails on the script before D-151."""

from __future__ import annotations

from tests.deployment.test_d105_scripts import Server, server  # noqa: F401  (a fixture)


def test_the_command_runs_where_the_api_runs_with_the_terminals_own_answers(
    server: Server,  # noqa: F811
) -> None:
    for words, language in (
        (("staff-authenticator",), "am"),
        (("staff-authenticator", "en"), "en"),
    ):
        done = server.deploy_sh(*words)
        assert done.returncode == 0, done.stderr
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
