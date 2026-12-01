"""D-111 in deploy.sh, against the stand-in for `docker` of test_d105_scripts:

- the bot check switched off (PROVISIONAL P-111-1) is said by `status` and
  `check` every time, in English and in Amharic.
"""

from __future__ import annotations

from tests.deployment.test_d105_scripts import Server, server  # noqa: F401  (the fixture)


def _switch_off(server: Server) -> None:  # noqa: F811
    compose_env = server.config / "compose.env"
    compose_env.write_text(compose_env.read_text() + "MARKX_BOT_CHECK_PROVIDER=off\n")


def test_status_says_loudly_that_the_bot_check_is_off(server: Server) -> None:  # noqa: F811
    quiet = server.deploy_sh("status")
    assert "TURNSTILE" not in quiet.stdout
    _switch_off(server)
    status = server.deploy_sh("status")
    lines = status.stdout.splitlines()
    # At the very top (after the stand-in server's own "REHEARSAL" line).
    first = 1 if lines[0].startswith("REHEARSAL:") else 0
    assert lines[first].startswith(
        "!! THE 'ARE YOU A PERSON' CHECK (TURNSTILE) IS OFF (MARKX_BOT_CHECK_PROVIDER=off in "
    ), status.stdout
    assert "PROVISIONAL P-111-1" in status.stdout
    assert "«ሰው ነዎት?» የሚለው ማረጋገጫ (Turnstile) ጠፍቷል" in status.stdout


def test_check_says_it_too(server: Server) -> None:  # noqa: F811
    _switch_off(server)
    check = server.deploy_sh("check")
    # The rest of this server's layout is incomplete, so check fails; the
    # notice is printed all the same, before the verdict.
    assert "THE 'ARE YOU A PERSON' CHECK (TURNSTILE) IS OFF" in check.stdout
    assert "ጊዜያዊ P-111-1" in check.stdout
