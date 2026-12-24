"""D-145: the front door (nginx) runs with the settings of the code after every
deployment and every return to an older release, never with settings that nginx
refuses, and the image builder's memory is cut after a deployment.

Against the stand-in for `docker` of `test_deploy_newer_schema.py`, which here also
plays nginx, the container of the front door and the image builder. With the real
Docker: `infra/production/rehearsal/rehearse.sh`.

Every test here fails on the script before D-145.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.deployment.test_deploy_newer_schema import (
    DEPLOY,
    FAKE_DOCKER,
    Server,
    server,  # noqa: F401  (a fixture)
)

NGINX = DEPLOY.parent / "nginx"
# nginx refuses what holds "nonsense". `up` starts the front door with the folder it is
# given; `inspect` says which that was.
MORE = r"""printf '%s|%s\n' "${MARKX_PROXY_SETTINGS_DIR:-}" "$*" >> "$FAKE_LOG.dirs"
if [[ "$1" == builder ]]; then
  if [[ "$*" == *--help* ]]; then echo "$FAKE_PRUNE_HELP"; else echo "Total: 4.6GB"; fi
  exit "${FAKE_PRUNE_EXIT:-0}"
fi
if [[ "$1" == inspect ]]; then cat "$FAKE_LOG.door"; exit 0; fi
if [[ " $* " == *" proxy nginx -t "* ]]; then
  if grep -rq nonsense "$MARKX_PROXY_SETTINGS_DIR"; then echo 'unknown directive "nonsense"'; exit 1; fi
fi
if [[ " $* " == *" up "* && ( " $* " == *" proxy "* || " $* " == *" --remove-orphans "* ) ]]; then
  printf '%s/templates' "${MARKX_PROXY_SETTINGS_DIR:-/code/nginx}" > "$FAKE_LOG.door"
fi
if [[ " $* " == *" ps "*" proxy"* && -f "$FAKE_LOG.door" ]]; then echo a-container; fi
"""


@pytest.fixture
def door(server: Server) -> Server:  # noqa: F811
    """A server whose code has nginx's settings in a folder that a test may change."""
    docker = server.root / "bin" / "docker"
    first = 'args=" $* "\n'
    assert FAKE_DOCKER.count(first) == 1
    docker.write_text(FAKE_DOCKER.replace(first, first + MORE))
    shutil.copytree(NGINX, server.root / "nginx")
    server.env["MARKX_PROXY_SOURCE_DIR"] = str(server.root / "nginx")
    server.env["FAKE_PRUNE_HELP"] = "--max-used-space bytes"
    return server


def _with(door: Server, words: str) -> None:
    template = door.root / "nginx" / "templates" / "markx.conf.template"
    template.write_text(f"{template.read_text()}\n# {words}\n")


def _deploy(door: Server, release: str = "next") -> subprocess.CompletedProcess[str]:
    """`deploy`, without the look at the server's files and certificate."""
    return door.run(f'source "$DEPLOY"; cmd_check() {{ :; }}; cmd_deploy {release}')


def _folder(door: Server) -> Path:
    """What the front door was last started with."""
    return Path((door.root / "docker.log.door").read_text()).parent


def test_a_deployment_gives_the_front_door_a_copy_of_the_settings_that_were_tried(
    door: Server,
) -> None:
    _with(door, "first")
    done = _deploy(door)
    assert done.returncode == 0, done.stdout + done.stderr
    folder = _folder(door)
    assert folder.parent == door.config / "proxy-settings"
    for file in ("nginx.conf", "templates/markx.conf.template", "snippets/tls.conf"):
        assert (folder / file).read_bytes() == (door.root / "nginx" / file).read_bytes()
        assert (folder / file).stat().st_mode & 0o777 == 0o644
    assert folder.stat().st_mode & 0o777 == 0o755
    # nginx tried them before anything else was asked of Docker but what the check does.
    order = [line for line in door.log if " run " in f" {line} " or " build " in f" {line} "]
    assert "proxy nginx -t" in order[0]
    assert "--no-deps" in order[0]
    assert "front door: it runs with the settings of the code here" in done.stdout


def test_other_settings_are_another_folder_and_the_same_ones_are_the_same(door: Server) -> None:
    assert _deploy(door).returncode == 0
    first = _folder(door)
    assert _deploy(door, "again").returncode == 0
    assert _folder(door) == first
    _with(door, "changed")
    assert "OTHER settings than the code here" in door.deploy_sh("status").stdout
    assert door.run('source "$DEPLOY"; cmd_rollback old').returncode == 0
    assert _folder(door) != first
    assert "it runs with the settings of the code here" in door.deploy_sh("status").stdout
    # Back again: the folder is there and is taken again.
    shutil.rmtree(door.root / "nginx")
    shutil.copytree(NGINX, door.root / "nginx")
    assert _deploy(door, "third").returncode == 0
    assert _folder(door) == first


@pytest.mark.parametrize("how", ["cmd_deploy next", "cmd_rollback old"])
def test_settings_that_nginx_refuses_stop_it_before_anything_changes(
    door: Server, how: str
) -> None:
    assert _deploy(door).returncode == 0
    folder, kept = _folder(door), sorted((door.config / "proxy-settings").iterdir())
    releases, asked = door.releases(), len(door.log)
    _with(door, "nonsense")
    done = door.run(f'source "$DEPLOY"; cmd_check() {{ :; }}; {how}')
    assert done.returncode != 0
    assert 'unknown directive "nonsense"' in done.stdout
    assert "Nothing was changed: the site runs as before" in done.stderr
    since = [f" {line} " for line in door.log[asked:]]
    assert not [line for line in since if " up " in line or " build " in line or " stop " in line]
    assert not [line for line in since if "migrate" in line or "markx.backup" in line]
    assert (_folder(door), door.releases()) == (folder, releases)
    assert sorted((door.config / "proxy-settings").iterdir()) == kept


def test_the_automatic_return_gives_the_front_door_the_settings_of_the_code(door: Server) -> None:
    _with(door, "new")
    done = door.run(
        'source "$DEPLOY"; cmd_check() { :; }; n=0\n'
        # The new release starts, and then does not answer; the old one does.
        "running_ok() { (( n++ )); (( n > 1 )); }\n"
        "cmd_deploy next"
    )
    assert "old is running again, verified" in done.stderr
    assert "# new" in (_folder(door) / "templates" / "markx.conf.template").read_text()


def test_the_front_door_is_started_again_only_once_the_rest_runs(door: Server) -> None:
    """One that gets other settings stops first: a release that never gets well must not
    take it along."""
    done = door.run(
        'source "$DEPLOY"; cmd_check() { :; }; recover() { fail "FAILED"; }\n'
        'real() { docker compose -f x --env-file y "$@"; }\n'
        'compose() { if [[ "$*" == "up -d --wait api worker web" ]]; then return 1; fi; real "$@"; }\n'
        "cmd_deploy next"
    )
    assert "FAILED" in done.stderr
    assert not (door.root / "docker.log.door").exists()
    for function in ("start_built_release() {", "cmd_deploy() {"):
        body = DEPLOY.read_text().split(function)[1].split("\n}\n")[0]
        assert body.index("api worker web ||") < body.index(
            "proxy" if "start" in function else "--remove-orphans"
        )


def test_status_does_not_know_a_front_door_from_before(door: Server) -> None:
    (door.root / "docker.log.door").write_text(f"{NGINX}/templates")
    said = door.deploy_sh("status").stdout
    assert "which settings it runs with" in said
    assert "UNKNOWN" in said
    (door.root / "docker.log.door").unlink()
    assert "front door: not running" in door.deploy_sh("status").stdout


def test_a_copy_that_somebody_changed_is_not_taken(door: Server) -> None:
    assert _deploy(door).returncode == 0
    copy = _folder(door) / "nginx.conf"
    copy.write_text(copy.read_text() + "# by hand\n")
    done = _deploy(door, "again")
    assert done.returncode != 0
    assert "by hand" in done.stderr
    assert "OTHER" in door.deploy_sh("status").stdout


# -- the image builder's memory --------------------------------------------------------------


def test_the_builders_memory_is_cut_after_a_deployment_that_was_verified(door: Server) -> None:
    done = _deploy(door)
    assert "given back: Total: 4.6GB" in done.stdout
    asked = [line.split(" ", 1)[1] for line in door.log if " builder prune --force" in line]
    assert asked == ["builder prune --force --max-used-space 3GB"]
    after = [line for line in door.log if "builder" in line or "healthz" in line]
    assert "builder" in after[-1]  # the last thing, once the site answers
    # Nothing is ever pruned but that: no image, container, volume, network or system.
    script = DEPLOY.read_text()
    code = [line for line in script.splitlines() if not line.lstrip().startswith("#")]
    assert [line.strip() for line in code if " prune" in line and "--help" not in line] == [
        'docker builder prune --force "$limit" "$build_cache_limit" 2>&1 | grep -i \'^total\' '
        "| sed 's/^/   given back: /'"
    ]


def test_an_older_docker_has_another_word_for_the_limit(door: Server) -> None:
    door.env["FAKE_PRUNE_HELP"] = "--keep-storage bytes"
    _deploy(door)
    assert any("builder prune --force --keep-storage 3GB" in line for line in door.log)


def test_a_memory_that_cannot_be_cut_changes_nothing_else(door: Server) -> None:
    done = door.run('source "$DEPLOY"; cmd_check() { :; }; cmd_deploy next', FAKE_PRUNE_EXIT="1")
    assert done.returncode == 0
    assert "could not be cut; nothing else is affected" in done.stdout
    assert door.releases()[-1] == "deploy next"


def test_it_is_not_cut_when_the_deployment_failed(door: Server) -> None:
    _with(door, "nonsense")
    assert _deploy(door).returncode != 0
    assert not any("builder" in line for line in door.log)
