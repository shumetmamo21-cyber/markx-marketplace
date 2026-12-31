"""The site moves to its own domain and back, by one setting (D-197; infra/production/domain.sh).

deploy.sh itself runs, with stand-ins for Docker, certbot, the names' lookup and what the site answers.
The front door's own rules are tried with the real nginx in the rehearsal.
"""

# The deploy.sh fixture is imported; a test naming it as a parameter is not a redefinition.
# ruff: noqa: F811

from __future__ import annotations

import fcntl
import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.deployment.test_d105_scripts import DEPLOY, ROOT, Server, server  # noqa: F401  (fixture)
from tests.deployment.test_launch_script import _bash as _launch

BASE = "35-234-81-91.sslip.io"
NUMBER = "35.234.81.91"
NAME = "abuvo.test"
TEMPLATE = ROOT / "infra" / "production" / "nginx" / "templates" / "markx.conf.template"


def _program(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def _certificate(folder: Path, *names: str, days: int = 90) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    alt = ",".join(f"DNS:{name}" for name in names)
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(days), "-subj",
         f"/CN={names[0]}", "-addext", f"subjectAltName={alt}", "-keyout",
         str(folder / "privkey.pem"), "-out", str(folder / "fullchain.pem")],
        check=True, capture_output=True,
    )  # fmt: skip


@pytest.fixture
def live(server: Server) -> Server:
    """The live server as it is: at the address of its number, with a certificate for it."""
    bin_dir, root = server.root / "bin", server.root
    # Whoever runs these tests need not be the machine's administrator.
    _program(
        bin_dir / "install",
        'words=(); while (( $# )); do case "$1" in -o|-g) shift 2 ;; *) words+=("$1"); shift ;; esac; done\n'
        'exec /usr/bin/install "${words[@]}"\n',
    )
    docker = bin_dir / "docker"
    docker.write_text(
        docker.read_text().replace(
            'case "$args" in',
            'case "$args" in\n  *" ps --status running -q proxy"*) echo proxy-id; exit 0 ;;\n'
            '  *" up -d --wait "*) [[ -z "${FAKE_UP_FAILS:-}" ]] || { rm -f "$FAKE_ROOT/up"; exit 1; } ;;',
        )
    )
    # What each name leads to, and what the site answers at each: files that a test writes.
    _program(bin_dir / "resolves", 'cat "$FAKE_ROOT/names/$1" 2>/dev/null\n')
    _program(
        bin_dir / "curl",
        'host="$(printf "%s\\n" "$@" | sed -n "s#^https://\\([^:/]*\\).*#\\1#p" | tail -1)"\n'
        '[[ -f "$FAKE_ROOT/answers/$host" ]] || exit 7\n'
        # The site answers only where its settings say that it is.
        'grep -qx "MARKX_SITE_HOSTNAME=$host" "$MARKX_COMPOSE_ENV" || exit 60\n'
        'echo \'{"status":"ready"}\'\n',
    )
    _program(bin_dir / "sleep", "exit 0\n")
    _program(
        bin_dir / "certbot",
        'echo "$*" >> "$FAKE_ROOT/certbot.calls"\nname="$(sed "s/.*--cert-name //; s/ .*//" <<< "$*")"\n'
        'given="$FAKE_ROOT/given"; [[ "$name" == "$FAKE_NAME" ]] || given="$FAKE_ROOT/given-$name"\n'
        '[[ -d "$given" ]] || { echo "too many" >&2; exit 1; }\n'
        'mkdir -p "$FAKE_ROOT/letsencrypt/live"; rm -rf "$FAKE_ROOT/letsencrypt/live/$name"\n'
        'cp -R "$given" "$FAKE_ROOT/letsencrypt/live/$name"\n'
        "exit 0\n",
    )
    compose_env = server.config / "compose.env"
    compose_env.write_text(
        compose_env.read_text()
        + f"MARKX_SITE_HOSTNAME={BASE}\nMARKX_PUBLIC_ORIGIN=https://{BASE}\n"
        "MARKX_TLS_RENEWAL=certbot\nMARKX_ACME_EMAIL=none\n"
    )
    (server.config / "api.env").write_text(
        f"MARKX_SECRET_KEY=not-a-secret\nMARKX_PUBLIC_ORIGIN=https://{BASE}\n"
    )
    _certificate(server.tls, BASE)
    (root / "names").mkdir()
    (root / "answers").mkdir()
    for host in (BASE, NAME):
        (root / "answers" / host).touch()
    server.env |= {
        "FAKE_ROOT": str(root), "FAKE_NAME": NAME, "MARKX_CERTBOT_COMMAND": "certbot",
        "MARKX_RESOLVE_COMMAND": "resolves", "MARKX_LETSENCRYPT_DIR": str(root / "letsencrypt"),
    }  # fmt: skip
    return server


def _leads(live: Server, *numbers: str, www: tuple[str, ...] | None = None) -> None:
    (live.root / "names" / NAME).write_text("".join(f"{one}  STREAM\n" for one in numbers))
    (live.root / "names" / f"www.{NAME}").write_text(
        "".join(f"{one}  STREAM\n" for one in (numbers if www is None else www))
    )


def _settings(live: Server) -> dict[str, str]:
    lines = (live.config / "compose.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def _names_in(certificate: Path) -> set[str]:
    text = subprocess.run(
        ["openssl", "x509", "-in", str(certificate), "-noout", "-ext", "subjectAltName"],
        check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip
    return set(re.findall(r"DNS:([^,\s]+)", text))


def _said(done: subprocess.CompletedProcess[str]) -> str:
    (line,) = [one for one in done.stdout.splitlines() if one.startswith("domain: ")]
    return line


def _is_as_before(live: Server) -> None:
    now = _settings(live)
    assert now["MARKX_SITE_HOSTNAME"] == BASE
    assert now["MARKX_PUBLIC_ORIGIN"] == f"https://{BASE}"
    assert f"MARKX_PUBLIC_ORIGIN=https://{BASE}\n" in (live.config / "api.env").read_text()
    assert _names_in(live.tls / "fullchain.pem") == {BASE}


def test_one_setting_moves_everything_and_the_old_address_leads_on(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    done = live.deploy_sh("domain", f"https://WWW.{NAME.capitalize()}/")  # as somebody may type it
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        _said(done)
        == f"domain: https://{NAME} since now; https://www.{NAME} and https://{BASE} lead there"
    )
    now = _settings(live)
    assert now["MARKX_DOMAIN"] == NAME
    assert now["MARKX_SITE_HOSTNAME"] == NAME
    assert now["MARKX_PUBLIC_ORIGIN"] == f"https://{NAME}"
    assert now["MARKX_BASE_HOSTNAME"] == now["MARKX_OTHER_HOSTNAMES"] == BASE
    assert now["MARKX_WWW_HOSTNAME"] == f"www.{NAME}"
    # What the links in messages, emails and the bot begin with.
    api = (live.config / "api.env").read_text()
    assert api == f"MARKX_SECRET_KEY=not-a-secret\nMARKX_PUBLIC_ORIGIN=https://{NAME}\n"
    assert _names_in(live.tls / "fullchain.pem") == {NAME, f"www.{NAME}"}
    assert _names_in(live.tls / "other" / "fullchain.pem") == {BASE}
    assert any("telegram_setup webhook" in line for line in live.log), "Telegram has to know it"
    asked = (live.root / "certbot.calls").read_text()
    assert f"--cert-name {NAME} " in asked
    assert f"-d {NAME} -d www.{NAME} " in asked
    # Once more changes nothing and asks nobody for anything.
    before = len(live.log)
    again = live.deploy_sh("domain", "apply")
    assert (
        _said(again) == f"domain: https://{NAME}; https://www.{NAME} and https://{BASE} lead there"
    )
    assert not any(" up -d" in line for line in live.log[before:])
    assert (live.root / "certbot.calls").read_text() == asked
    assert list(live.config.glob(".before-the-move*")) == []


@pytest.mark.parametrize(
    ("numbers", "www", "why"),
    [
        ((), (), f"{NAME} leads nowhere yet. A line of kind A for it must say {NUMBER}"),
        ((NUMBER,), (), f"www.{NAME} leads nowhere yet"),
        (("203.0.113.7",), None, f"{NAME} leads to 203.0.113.7, not only to this server ({NUMBER})"),
        ((NUMBER, "2001:db8::1"), None, f"{NAME} leads to 2001:db8::1 {NUMBER}, not only to this server"),
        ((NUMBER,), None, f"Let's Encrypt gave no certificate for {NAME} and www.{NAME}"),
    ],
)  # fmt: skip
def test_when_the_name_or_its_certificate_is_missing_the_site_stays_and_one_line_says_why(
    live: Server, numbers: tuple[str, ...], www: tuple[str, ...] | None, why: str
) -> None:
    _leads(live, *numbers, www=www)
    done = live.deploy_sh("domain", NAME)
    assert done.returncode == 3
    assert _said(done).startswith("domain: NOT YET: ")
    assert why in _said(done).replace(f"{NUMBER} 2001:db8::1", f"2001:db8::1 {NUMBER}")
    assert _said(done).endswith(f"The site stays at https://{BASE}")
    _is_as_before(live)
    # It was asked for: the next launch, or this line again, does it as soon as it is possible.
    assert _settings(live)["MARKX_DOMAIN"] == NAME
    assert not any(" up -d" in line for line in live.log), "nothing was started again"
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert live.deploy_sh("domain", "apply").returncode == 0
    assert _settings(live)["MARKX_SITE_HOSTNAME"] == NAME


def test_a_site_that_does_not_answer_there_is_put_back(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    (live.root / "answers" / NAME).unlink()
    done = live.deploy_sh("domain", NAME)
    assert done.returncode == 3
    assert (
        _said(done)
        == f"domain: NOT YET: the site did not answer at https://{NAME}. It stays at https://{BASE}"
    )
    _is_as_before(live)
    assert (
        len([line for line in live.log if " up -d --wait api worker web" in line]) == 2
    )  # there, and back


def test_going_back_is_one_setting_too(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert live.deploy_sh("domain", NAME).returncode == 0
    done = live.deploy_sh("domain", "none")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        _said(done)
        == f"domain: none; the site is back at https://{BASE}, and https://{NAME} leads there"
    )
    _is_as_before(live)
    now = _settings(live)
    assert now["MARKX_DOMAIN"] == ""
    assert now["MARKX_OTHER_HOSTNAMES"] == f"{NAME} www.{NAME}"
    assert _names_in(live.tls / "other" / "fullchain.pem") == {NAME, f"www.{NAME}"}
    # And there once more, with the certificate that is still good.
    assert live.deploy_sh("domain", NAME).returncode == 0
    assert _names_in(live.tls / "fullchain.pem") == {NAME, f"www.{NAME}"}
    assert _names_in(live.tls / "other" / "fullchain.pem") == {BASE}
    assert len((live.root / "certbot.calls").read_text().splitlines()) == 1


@pytest.mark.parametrize(
    "wrong",
    ["abuvo", "abuvo..com", "-a.com", "a b.com", "35-1-1-1.sslip.io", "$(id).com", "1.2.3.4"],
)
def test_what_is_no_domain_is_refused_and_written_nowhere(live: Server, wrong: str) -> None:
    before = (live.config / "compose.env").read_text()
    done = live.deploy_sh("domain", wrong)
    assert done.returncode == 1
    assert "is no name of a site" in done.stderr
    assert (live.config / "compose.env").read_text() == before


def test_a_renewed_certificate_goes_where_its_address_is(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert live.deploy_sh("domain", NAME).returncode == 0
    for folder, names, place in (
        ("one", (NAME, f"www.{NAME}"), live.tls), ("two", (BASE,), live.tls / "other"),
    ):  # fmt: skip
        _certificate(live.root / folder, *names)
        done = live.deploy_sh(
            "certificate", "install-renewed", RENEWED_LINEAGE=str(live.root / folder)
        )
        assert done.returncode == 0, done.stdout + done.stderr
        new = (live.root / folder / "fullchain.pem").read_bytes()
        assert (place / "fullchain.pem").read_bytes() == new
    _certificate(live.root / "three", "elsewhere.test")
    done = live.deploy_sh(
        "certificate", "install-renewed", RENEWED_LINEAGE=str(live.root / "three")
    )
    assert done.returncode == 0
    assert "for no address that the front door has now" in done.stdout


# -- a move that is broken off, and what changes around the site (the review) ---------------------

OTHER_NUMBER = "34-1-2-3.sslip.io"


def _stop_at(live: Server, what: str) -> None:
    """The next start of the containers is cut: the machine goes off, or the reader goes away."""
    docker = live.root / "bin" / "docker"
    docker.write_text(
        docker.read_text().replace(
            '*" up -d --wait "*)',
            f'*" up -d --wait "*) if [[ -f "$FAKE_ROOT/cut" ]]; then rm "$FAKE_ROOT/cut"; {what}; fi;',
            1,
        )
    )
    (live.root / "cut").touch()


def _looks_at_the_certificate(live: Server) -> None:
    """The site answers as to a browser: only with a certificate that is good for the name."""
    _program(
        live.root / "bin" / "curl",
        'host="$(printf "%s\\n" "$@" | sed -n "s#^https://\\([^:/]*\\).*#\\1#p" | tail -1)"\n'
        'grep -qx "MARKX_SITE_HOSTNAME=$host" "$MARKX_COMPOSE_ENV" || exit 60\n'
        f'openssl x509 -in {live.tls}/fullchain.pem -noout -checkhost "$host" | grep -q "does match" || exit 60\n'
        f"openssl x509 -in {live.tls}/fullchain.pem -noout -checkend 0 >/dev/null || exit 60\n"
        'echo \'{"status":"ready"}\'\n',
    )


@pytest.mark.parametrize("next_command", [("domain", "apply"), ("deploy", "rel2")])
def test_a_move_that_was_broken_off_is_never_said_to_be_done(
    live: Server, next_command: tuple[str, str]
) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    _stop_at(live, "kill -9 $PPID")
    assert live.deploy_sh("domain", NAME).returncode == -9
    before = len(live.log)
    again = live.deploy_sh(*next_command)
    assert "a move of the site was broken off before" in again.stdout, again.stdout + again.stderr
    assert _settings(live)["MARKX_DOMAIN"] == NAME, "what the founder asked for stays asked for"
    assert list(live.config.glob(".before-the-move*")) == []
    if next_command[0] == "deploy":  # with the settings of before; the launch then moves the site
        # It did not come to its start here: until then the move is not settled.
        assert (live.config / ".move-under-way").read_text() == "start again\n"
        _is_as_before(live)
        return
    assert not (live.config / ".move-under-way").exists()
    assert again.returncode == 0, again.stdout + again.stderr
    assert _said(again).startswith(f"domain: https://{NAME} since now")
    assert any(" up -d --wait api worker web" in line for line in live.log[before:])
    assert any("telegram_setup webhook" in line for line in live.log[before:])


def test_a_way_back_that_was_broken_off_is_done_the_next_time(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert live.deploy_sh("domain", NAME).returncode == 0
    _stop_at(live, "kill -9 $PPID")
    assert live.deploy_sh("domain", "none").returncode == -9
    before = len(live.log)
    assert live.deploy_sh("domain", "none").returncode == 0
    _is_as_before(live)
    assert any(" up -d --wait api worker web" in line for line in live.log[before:])


def test_what_was_written_since_a_cut_stays(live: Server) -> None:
    """The launch writes its settings before it deploys, and the visit a new token or password."""
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    _stop_at(live, "kill -9 $PPID")
    assert live.deploy_sh("domain", NAME).returncode == -9
    api, compose = live.config / "api.env", live.config / "compose.env"
    api.write_text(api.read_text().replace("not-a-secret", "a-new-one") + "MARKX_NEW=1\n")
    compose.write_text(compose.read_text() + "MARKX_ALSO_NEW=2\n")
    assert live.deploy_sh("domain", "apply").returncode == 0
    assert api.read_text() == (
        f"MARKX_SECRET_KEY=a-new-one\nMARKX_PUBLIC_ORIGIN=https://{NAME}\nMARKX_NEW=1\n"
    )
    assert _settings(live)["MARKX_ALSO_NEW"] == "2"


@pytest.mark.parametrize("what", ["a deployment that stopped", "a second cut"])
def test_after_a_cut_the_containers_are_started_again_before_anything_is_said(
    live: Server, what: str
) -> None:
    """The settings are back, and the containers are still those of the other address. The front door
    answers for its health at both, so only a start that succeeded settles it."""
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    _stop_at(live, "kill -9 $PPID")
    assert live.deploy_sh("domain", NAME).returncode == -9
    if what == "a second cut":
        (live.root / "cut").touch()
        assert live.deploy_sh("domain", "none").returncode == -9
    else:
        (live.tls / "privkey.pem").chmod(0o644)  # the check before a deployment refuses that
        assert live.deploy_sh("deploy", "rel2").returncode == 1
    _program(live.root / "bin" / "curl", 'echo \'{"status":"ready"}\'\n')  # at both addresses
    before = len(live.log)
    done = live.deploy_sh("domain", "none")
    assert done.returncode == 0, done.stdout + done.stderr
    assert any(" up -d --wait api worker web" in line for line in live.log[before:])
    assert not (live.config / ".move-under-way").exists()
    _is_as_before(live)


def test_one_command_at_a_time(live: Server) -> None:
    with (live.config / ".one-at-a-time").open("w") as turn:
        fcntl.flock(turn, fcntl.LOCK_EX)
        for words in (("domain", NAME), ("deploy", "rel2"), ("search-engines", "closed")):
            done = live.deploy_sh(*words)
            assert done.returncode == 1
            assert "by another command" in done.stderr
    _is_as_before(live)


def test_a_connection_that_is_lost_does_not_end_a_move_in_the_middle(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    (live.root / "answers" / NAME).unlink()  # so everything has to be put back, unheard
    _stop_at(live, "kill -HUP $PPID; echo starting >&2")
    moving = subprocess.Popen(
        ["bash", str(DEPLOY), "domain", NAME], env=live.env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )  # fmt: skip
    assert moving.stdout is not None
    moving.stdout.readline()
    moving.stdout.close()
    assert moving.wait(60) == 3
    _is_as_before(live)
    assert list(live.config.glob(".before-the-move*")) == []
    assert len([x for x in live.log if " up -d --wait api worker web" in x]) == 2


def test_it_is_not_said_to_be_there_when_it_does_not_answer_there(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert live.deploy_sh("domain", NAME).returncode == 0
    (live.root / "answers" / NAME).unlink()
    done = live.deploy_sh("domain", "apply")
    assert done.returncode == 3
    assert "NOT RIGHT: the site does not answer" in _said(done)


def test_a_server_with_another_number_gets_the_certificate_of_its_new_address(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert live.deploy_sh("domain", NAME).returncode == 0
    # What the launch writes when the server's number is another one.
    settings = live.config / "compose.env"
    settings.write_text(settings.read_text().replace(BASE, OTHER_NUMBER))
    _looks_at_the_certificate(live)
    # Nobody gives one: the way back is not begun, and the site stays reachable.
    done = live.deploy_sh("domain", "none")
    assert done.returncode == 3
    assert f"NOT CHANGED: there is no certificate for https://{OTHER_NUMBER}" in _said(done)
    assert _settings(live)["MARKX_SITE_HOSTNAME"] == NAME
    # The name still leads to the number before: nobody reaches the site, and one line says so.
    assert live.deploy_sh("domain", "").returncode == 0
    (live.config / "compose.env").write_text(
        re.sub(r"MARKX_DOMAIN=.*", f"MARKX_DOMAIN={NAME}", settings.read_text())
    )
    _certificate(live.root / f"given-{OTHER_NUMBER}", OTHER_NUMBER)
    done = live.deploy_sh("domain", "apply")
    assert done.returncode == 3
    assert f"NOT REACHED: {NAME} leads to {NUMBER}, and this server is 34.1.2.3" in _said(done)
    assert _names_in(live.tls / "other" / "fullchain.pem") == {OTHER_NUMBER}
    assert live.deploy_sh("domain", "none").returncode == 0
    assert _settings(live)["MARKX_SITE_HOSTNAME"] == OTHER_NUMBER


def test_the_certificate_of_the_address_before_is_watched_and_asked_for_again(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert live.deploy_sh("domain", NAME).returncode == 0
    (live.tls / "other" / "privkey.pem").chmod(0o600)
    _certificate(live.tls / "other", BASE, days=5)
    done = live.deploy_sh("certificate", "check")
    assert done.returncode != 0
    assert f"the certificate of the address before, {BASE}, expires in" in done.stderr
    _certificate(live.root / f"given-{BASE}", BASE)
    assert live.deploy_sh("domain", "apply").returncode == 0
    assert live.deploy_sh("certificate", "check").returncode == 0


def test_what_was_stopped_on_purpose_is_not_started_by_a_move(live: Server) -> None:
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    (live.config / "deploy-halted").write_text("failed_release=rel1\n")
    done = live.deploy_sh("domain", NAME)
    assert done.returncode == 3
    assert "the last deployment halted" in _said(done)
    _is_as_before(live)
    assert not any(" up -d" in line for line in live.log)


def test_no_browser_keeps_the_way_from_one_address_to_the_other() -> None:
    """A redirect that is kept for good would send people round in a circle after a way back."""
    text = TEMPLATE.read_text(encoding="utf-8")
    assert not re.search(r"return 30[18]\b", text)
    for block in text.split("\nserver {")[1:]:
        if re.search(r"return 30[27] https://", block):
            assert 'add_header Cache-Control "no-store" always;' in block


def test_the_front_door_keeps_every_link_of_the_old_address() -> None:
    """The rules themselves; the rehearsal asks the real nginx."""
    text = TEMPLATE.read_text(encoding="utf-8")
    old = text.split("server_name ${MARKX_OTHER_HOSTNAMES};")[1].split("\nserver {")[0]
    assert old.count("https://${MARKX_SITE_HOSTNAME}$request_uri") == 3  # path and query, whole
    assert "location = /api/v1/telegram/webhook" in old
    # The page has no words of its own for it (D-201): they come from here, and are those of the messages.
    said = re.search(r"return 409 '(\{.*\})';", old)
    assert said is not None
    error = json.loads(said[1])["error"]
    assert error["code"] == "site_moved"
    assert set(error["details"]) == {"en", "am"}
    for language, words in error["details"].items():
        messages = (ROOT / "apps" / "web" / "messages" / f"{language}.json").read_text()
        assert json.loads(messages)["apiErrors"]["site_moved"] == words
    assert DEPLOY.read_text().count('source "$here/domain.sh"') == 1


def test_the_launch_goes_on_when_a_server_has_no_domain_setting_yet(tmp_path: Path) -> None:
    """Every server from before D-197 is one. The launch stops at any command that fails, and to ask
    for a setting that is not there is no failure (the rehearsal found it)."""
    settings = tmp_path / "compose.env"
    settings.write_text("MARKX_SITE_HOSTNAME=35-234-81-91.sslip.io\nMARKX_ENV=production\n")
    script = f"""
      set -euo pipefail
      wanted="$(get_line {settings} MARKX_DOMAIN)"
      site="$(get_line {settings} MARKX_SITE_HOSTNAME)"
      echo "goes on: [$wanted] [$site]"
    """
    done = _launch(script)
    assert done.stdout.strip() == "goes on: [] [35-234-81-91.sslip.io]", done.stderr


def test_a_server_whose_number_has_changed_starts_with_a_certificate_for_its_new_address(
    tmp_path: Path,
) -> None:
    """Without a domain the certificate that is there is for the number before, and the check before
    each start refuses that: the launch first makes one that the front door can start with."""
    _certificate(tmp_path / "tls", BASE)
    settings = tmp_path / "compose.env"

    def asked(host: str) -> list[str]:
        settings.write_text(f"MARKX_SITE_HOSTNAME={host}\n")
        done = _launch(f"""
          tls_dir={tmp_path}/tls; config_dir={tmp_path}; compose_env={settings}
          base_host={host}; host={host}; release=rel2; log_file={tmp_path}/log; : > "$log_file"
          MARKX_LAUNCH_SKIP_APT=1
          step() {{ :; }}
          run_deploy_sh() {{ echo "asked: $*"; }}
          deploy_and_certify
        """)
        assert done.returncode == 0, done.stderr
        return [line for line in done.stdout.splitlines() if line.startswith("asked: ")]

    assert asked(OTHER_NUMBER)[:3] == [
        "asked: certificate temporary", "asked: deploy rel2", "asked: certificate issue",
    ]  # fmt: skip
    assert asked(BASE)[0] == "asked: deploy rel2"


@pytest.mark.parametrize("words", [("domain", NAME), ("search-engines", "closed")])
def test_what_the_database_reads_is_there_before_it_may_be_started(
    live: Server, words: tuple[str, str]
) -> None:
    """D-198: a launch may have stopped before it came so far, and the next start takes the database
    along with the new settings."""
    _leads(live, NUMBER)
    _certificate(live.root / "given", NAME, f"www.{NAME}")
    assert not (live.config / "database").exists()
    assert live.deploy_sh(*words).returncode == 0
    assert {one.name for one in (live.config / "database").iterdir()} == {
        "archive.sh", "alive.sh", "pg_hba.conf",
    }  # fmt: skip
