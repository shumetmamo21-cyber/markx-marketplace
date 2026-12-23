"""D-137: after a deployment that was verified, `deploy.sh` removes the images of
all but the last three releases that ran here; and nothing else, ever.

Against the stand-in for `docker` of `test_deploy_newer_schema.py`, which here
also lists images and removes them. With the real Docker:
`infra/production/rehearsal/rehearse.sh`.

Every test here fails on the script before D-137.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.deployment.test_deploy_newer_schema import (
    FAKE_DOCKER,
    Server,
    server,  # noqa: F401  (a fixture)
)

IMAGES = r"""if [[ "$1 $2" == "image ls" ]]; then cat "$FAKE_IMAGES"; exit 0; fi
if [[ "$1 $2" == "image rm" ]]; then
  [[ "$*" == "image rm $FAKE_IN_USE" ]] && exit 1
  echo "$3" >> "$FAKE_IMAGES.removed"; exit 0
fi
if [[ "$1" == image ]]; then exit 0; fi"""
OURS = ("api", "web", "backup")


@pytest.fixture
def full(server: Server) -> Server:  # noqa: F811
    """A server with the images of five releases, and of other things."""
    docker = server.root / "bin" / "docker"
    assert FAKE_DOCKER.count('if [[ "$1" == image ]]; then exit 0; fi') == 1
    docker.write_text(FAKE_DOCKER.replace('if [[ "$1" == image ]]; then exit 0; fi', IMAGES))
    images = [f"markx/{name} r{n}" for n in range(1, 7) for name in OURS]
    images += [
        "markx/api <none>", "markx/data r1", "other/markx/api r1", "markx/api-old r1",
        "postgres 17.12", "nginx r1", "<none> <none>",
    ]  # fmt: skip
    (server.root / "images").write_text("\n".join(images) + "\n")
    server.env["FAKE_IMAGES"] = str(server.root / "images")
    server.env["FAKE_IN_USE"] = "nothing"
    return server


def _log(server: Server, *lines: str) -> None:  # noqa: F811
    text = "".join(f"2026-12-2{i}T10:00:00Z {line}\n" for i, line in enumerate(lines))
    (server.config / "releases.log").write_text(text)


def _removed(server: Server) -> list[str]:  # noqa: F811
    path = Path(f"{server.env['FAKE_IMAGES']}.removed")
    return path.read_text().split() if path.exists() else []


def _after(server: Server, release: str, **env: str) -> str:  # noqa: F811
    done = server.run(f'source "$DEPLOY"; remove_old_images {release} || echo "STATUS $?"', **env)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _names(*releases: str) -> list[str]:
    return [f"markx/{name}:{release}" for release in releases for name in OURS]


def test_the_last_three_that_ran_stay_and_the_older_ones_go(full: Server) -> None:
    # r5 failed and never ran; r2 was gone back to after r4, so it is newer than r3.
    _log(full, "deploy r1", "deploy r2", "deploy r3", "deploy r4", "rollback r2", "deploy r6")
    out = _after(full, "r6")
    assert "kept: r6 r2 r4" in out
    assert _removed(full) == _names("r1", "r3", "r5")
    assert "STATUS" not in out


def test_nothing_else_is_asked_of_docker(full: Server) -> None:
    _log(full, "deploy r3", "deploy r4", "deploy r5", "deploy r6")
    _after(full, "r6")
    asked = {" ".join(line.split(" ")[1:3]) for line in full.log}
    assert asked == {"image ls", "image rm"}
    assert not any("-f" in line.split() or "--force" in line for line in full.log)


def test_one_that_is_still_in_use_stays_and_the_others_still_go(full: Server) -> None:
    _log(full, "deploy r3", "deploy r4", "deploy r5", "deploy r6")
    out = _after(full, "r6", FAKE_IN_USE="markx/web:r1")
    assert "markx/web:r1 stays" in out
    assert "STATUS 1" in out
    assert _removed(full) == [name for name in _names("r1", "r2", "r3") if name != "markx/web:r1"]


@pytest.mark.parametrize(
    "log",
    [
        (),  # the list is lost
        ("deploy r5", "deploy r6"),  # fewer than three are known
        ("deploy r2", "deploy r3", "deploy r4", "deploy r5"),  # not the one that runs
    ],
)
def test_when_it_is_not_sure_it_removes_nothing(full: Server, log: tuple[str, ...]) -> None:
    _log(full, *log)
    _after(full, "r6")
    assert _removed(full) == []


def test_only_a_deployment_that_was_verified_does_it() -> None:
    script = (
        Path(__file__).resolve().parents[4] / "infra" / "production" / "deploy.sh"
    ).read_text()
    assert script.count('remove_old_images "$release"') == 1
    deploy = script[script.index("cmd_deploy() {") : script.index("cmd_rollback() {")]
    done, removes = deploy.index("  verified\n"), deploy.index('remove_old_images "$release"')
    assert deploy.index("running_ok || recover") < done < removes
