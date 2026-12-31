"""D-194: the server takes the images that GitHub built, only when that is proved of exactly the commit it
starts, and builds them itself otherwise; and only one job, on main, may keep images.

With stand-ins for `docker` and for GitHub's program. With the real Docker, a real registry and an image
that GitHub really signed: `infra/production/rehearsal/`.
"""

from __future__ import annotations

import json
import os
import re
import runpy
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.standins.install import gives_no_file_away

ROOT = Path(__file__).resolve().parents[4]
PRODUCTION = ROOT / "infra" / "production"
FROM = "ghcr.io/shumetmamo21-cyber/markx-marketplace"
NAMES = ("api", "web", "backup")
CONTENT = {name: str(at) * 64 for at, name in enumerate(NAMES, 1)}

# Images by name, one file for each, whose words are the content; `pull` brings what the registry has.
DOCKER = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE/log"
key() { printf '%s' "$1" | tr '/:@' '___'; }
case "$1 $2" in
  "version --format") echo linux/amd64 ;;
  "pull --quiet") [[ -f "$FAKE/registry/$(key "$3")" ]] && cp "$FAKE/registry/$(key "$3")" "$FAKE/here/$(key "$3")" ;;
  "image inspect")
    if [[ "$*" == *RepoTags* ]]; then echo "${FAKE_UNNAMED:+0}"; exit; fi
    if [[ "$3" == --format ]]; then
      shift 4
      for one in "$@"; do
        [[ -f "$FAKE/here/$(key "$one")" ]] || exit 1
        if [[ "$FORMAT_ARCH" && "$one" == *@* ]]; then echo "$FORMAT_ARCH"; elif [[ "$one" == *@* ]]; then echo linux/amd64
        else cat "$FAKE/here/$(key "$one")"; fi
      done
    else shift 2; for one in "$@"; do [[ -f "$FAKE/here/$(key "$one")" ]] || exit 1; done; fi ;;
  "image rm") rm -f "$FAKE/here/$(key "$3")" ;;
  "tag "*) cp "$FAKE/here/$(key "$2")" "$FAKE/here/$(key "$3")" ;;
  "compose "*)
    if [[ " $* " == *" build "* ]]; then
      [[ -z "${FAKE_BUILD_FAILS:-}" ]] || exit 1
      for name in api web backup; do echo built-here > "$FAKE/here/$(key "markx/$name:$MARKX_RELEASE")"; done
    fi ;;
esac
"""
# Says what a real one says: the name and the content that were proved, or no.
GH = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE/asked"
[[ "$GH_TOKEN" == none && "$HOME" == "$GH_CONFIG_DIR" ]] || exit 9
image="${3#oci://}"; name="${image%:*}"; name="${name##*/}"
if [[ -n "${FAKE_SAYS:-}" ]]; then echo "$FAKE_SAYS" >&2; exit 1; fi
cat "$FAKE/proof/$name" 2>/dev/null || { echo "Error: verifying with issuer" >&2; exit 1; }
"""


class Machine:
    def __init__(self, root: Path) -> None:
        self.root, self.fake = root, root / "fake"
        for folder in ("bin", "etc", "fake/here", "fake/registry", "fake/proof"):
            (root / folder).mkdir(parents=True)
        for name, words in (("docker", DOCKER), ("gh", GH)):
            (root / "bin" / name).write_text(words)
            (root / "bin" / name).chmod(0o755)
        # The code as it lies on a server: one commit, and nothing changed since.
        self.code = root / "code"
        shutil.copytree(PRODUCTION, self.code / "infra" / "production")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")
        self.commit = self.git("rev-parse", "HEAD")
        self.release = self.commit[:12]
        self.settings = root / "etc" / "compose.env"
        self.settings.write_text(
            f"MARKX_ENV=local\nMARKX_CONFIG_DIR={root / 'etc'}\nMARKX_BACKUP_HOST_DIR={root / 'backups'}\n"
        )
        gives_no_file_away(root / "bin")
        self.env = {
            "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(root),
            "FAKE": str(self.fake), "FORMAT_ARCH": "", "MARKX_COMPOSE_ENV": str(self.settings),
            "MARKX_DEPLOY_REHEARSAL": "1", "MARKX_PROVING_PROGRAM": str(root / "bin" / "gh"),
        }  # fmt: skip
        self.github_has_them()

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *args], cwd=self.code,
            capture_output=True, text=True, check=True, timeout=30,
        )  # fmt: skip
        return done.stdout.strip()

    def github_has_them(self) -> None:
        for name in NAMES:
            (self.fake / "proof" / name).write_text(f"{FROM}/{name} {CONTENT[name]}\n")
            key = re.sub("[/:@]", "_", f"{FROM}/{name}@sha256:{CONTENT[name]}")
            (self.fake / "registry" / key).write_text(f"by-github-{name}\n")

    def images(self, *more: str, release: str | None = None, **env: str) -> str:
        done = subprocess.run(
            ["bash", str(self.code / "infra/production/deploy.sh"), "images",
             release or self.release, *more],
            env={**self.env, **env}, capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip
        self.status = done.returncode
        return done.stdout + done.stderr

    def here(self) -> dict[str, str]:
        return {one.name: one.read_text().strip() for one in sorted((self.fake / "here").iterdir())}

    def log(self, name: str = "log") -> list[str]:
        path = self.fake / name
        return path.read_text().splitlines() if path.exists() else []

    def built(self) -> bool:
        return any(" build " in f" {line} " for line in self.log())


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def test_the_images_of_exactly_this_commit_are_taken_once_they_are_proved(machine: Machine) -> None:
    said = machine.images()
    assert machine.status == 0, said
    assert said.count("images: READY-MADE: built by GitHub from this commit on main") == 1
    assert not machine.built()
    # Under the names that the Compose file uses, and under no other: else they would never leave the disk.
    assert machine.here() == {
        f"markx_{name}_{machine.release}": f"by-github-{name}" for name in NAMES
    }
    # What is asked of GitHub's program for each: this repository, this workflow, main, this commit, and
    # GitHub's own machines.
    asked = machine.log("asked")
    assert len(asked) == 3
    for name, line in zip(NAMES, asked, strict=True):
        assert line.startswith(f"attestation verify oci://{FROM}/{name}:{machine.commit} ")
        for part in (
            "--bundle-from-oci", "--repo shumetmamo21-cyber/markx-marketplace",
            "--cert-identity https://github.com/shumetmamo21-cyber/markx-marketplace"
            "/.github/workflows/images.yml@refs/heads/main",
            "--source-ref refs/heads/main", f"--source-digest {machine.commit}",
            "--deny-self-hosted-runners",
        ):  # fmt: skip
            assert part in line, part
    # By their content, never by the name that somebody could give to something else.
    pulled = [line for line in machine.log() if line.startswith("pull")]
    assert pulled == [f"pull --quiet {FROM}/{name}@sha256:{CONTENT[name]}" for name in NAMES]


def test_a_second_step_of_the_same_launch_does_not_ask_again(machine: Machine) -> None:
    machine.images()
    (machine.fake / "asked").unlink()
    said = machine.images(FAKE_SAYS="Error: it does not answer")
    assert "images: READY-MADE" in said
    assert machine.log("asked") == []
    # But when an image here is another one by now, what was proved before counts for nothing.
    (machine.fake / "here" / f"markx_web_{machine.release}").write_text("something else\n")
    assert "images: BUILT HERE" in machine.images(FAKE_SAYS="Error: it does not answer")


@pytest.mark.parametrize(
    ("what", "words"),
    [
        ("one is missing", "NOT PROVED"),
        ("GitHub does not answer", "has not signed them, keeps them closed, or did not answer"),
        ("closed", "has not signed them, keeps them closed, or did not answer"),
        ("nothing is signed yet", "has not signed them, keeps them closed, or did not answer"),
        ("the signatures cannot be looked at", "has not signed them, keeps them closed, or did"),
        ("the time is over", "has not signed them, keeps them closed, or did not answer"),
        ("signed for another image", "NOT PROVED"),
        ("more than one thing was signed", "NOT PROVED"),
        ("what was proved is not there", "they could not be fetched"),
        ("another kind of machine", "for another kind of machine"),
        ("switched off", "MARKX_READY_IMAGES=off"),
        ("the code was changed by hand", "not exactly one commit"),
        ("newer code lies here", "not exactly one commit"),
        ("a release that is no commit", "not exactly one commit"),
        ("no program for the proof", "program for the proof could not be fetched"),
    ],
)
def test_whatever_is_not_right_the_server_builds_them_itself(
    machine: Machine, what: str, words: str
) -> None:
    env: dict[str, str] = {}
    release = None
    proof, registry = machine.fake / "proof", machine.fake / "registry"
    if what == "one is missing":
        (proof / "backup").unlink()
    elif what == "GitHub does not answer":
        env["FAKE_SAYS"] = "Error: failed to fetch remote image: dial tcp: i/o timeout"
    elif what == "closed":
        env["FAKE_SAYS"] = "Error: failed to fetch remote image: DENIED: requested access"
    elif what == "nothing is signed yet":
        env["FAKE_SAYS"] = "Error: no attestations found in the OCI registry"
    elif what == "the signatures cannot be looked at":
        env["FAKE_SAYS"] = "Error: no valid Sigstore verifiers could be initialized"
    elif what == "the time is over":
        env["FAKE_SAYS"] = " "
    elif what == "signed for another image":
        (proof / "web").write_text(f"{FROM}/api {CONTENT['api']}\n")
    elif what == "more than one thing was signed":
        (proof / "web").write_text(f"{FROM}/web {CONTENT['web']}\n{FROM}/web {CONTENT['api']}\n")
    elif what == "what was proved is not there":
        next(registry.glob("*backup*")).unlink()
    elif what == "another kind of machine":
        env["FORMAT_ARCH"] = "linux/arm64"
    elif what == "switched off":
        machine.settings.write_text(machine.settings.read_text() + "MARKX_READY_IMAGES=off\n")
    elif what == "the code was changed by hand":
        (machine.code / "infra/production/compose.yaml").write_text("services: {}\n")
    elif what == "newer code lies here":
        machine.git("commit", "-q", "--allow-empty", "-m", "two")
    elif what == "a release that is no commit":
        release = "rehearsal-1"
    elif what == "no program for the proof":
        # Not in a rehearsal's way, and with a place for it that cannot be written.
        env |= {"MARKX_PROVING_PROGRAM": "", "MARKX_TOOLS_DIR": "/proc/nowhere"}
    said = machine.images(release=release, **env)
    assert machine.status == 0, said
    assert words in said
    assert said.count("images: BUILT HERE: ") == 1
    assert "READY-MADE" not in said
    here = machine.here()
    assert set(here.values()) == {"built-here"}, here
    assert len(here) == 3  # nothing that came and was not used stays on the disk
    # And whoever wants only the ready-made ones gets none, and nothing is built.
    (machine.fake / "log").unlink()
    machine.images("--ready-only", release=release, **env)
    assert machine.status == 1
    assert not machine.built()


def test_the_same_version_once_more_says_what_it_said(machine: Machine) -> None:
    """GitHub is ready while the server builds: what runs is what the server built, and it says so."""
    assert "images: BUILT HERE: GitHub has no images" in machine.images(FAKE_SAYS="Error: no such")
    (machine.fake / "log").unlink()
    said = machine.images()
    assert "images: BUILT HERE: GitHub has no images" in said
    assert "READY-MADE" not in said
    assert not machine.built()
    assert set(machine.here().values()) == {"built-here"}
    # A code that is not one commit could be another one by now: that is built again.
    (machine.code / "infra/production/compose.yaml").write_text("services: {}\n")
    machine.images()
    assert machine.built()


def test_whoever_switches_githubs_images_off_keeps_none_of_them(machine: Machine) -> None:
    assert "images: READY-MADE" in machine.images()
    machine.settings.write_text(machine.settings.read_text() + "MARKX_READY_IMAGES=off\n")
    said = machine.images()
    assert "images: BUILT HERE: MARKX_READY_IMAGES=off" in said
    assert "No such file" not in said
    assert set(machine.here().values()) == {"built-here"}


def test_a_nearly_full_disk_stops_it_before_the_first_image(machine: Machine) -> None:
    df = machine.root / "bin" / "df"
    df.write_text("#!/usr/bin/env bash\necho head; echo disk 90000000 1 1000000 99% /\n")
    df.chmod(0o755)
    said = machine.images()
    assert machine.status == 1
    assert "the disk is nearly full" in said
    assert machine.here() == {}
    assert not machine.built()


def test_what_a_release_had_under_its_name_does_not_stay_without_one(machine: Machine) -> None:
    """Docker's `<untagged>` images are on no list, and nothing would ever take them away."""
    machine.images("--ready-only")
    (machine.fake / "here" / f"markx_api_{machine.release}").write_text("an old one\n")
    machine.images(FAKE_UNNAMED="1")
    assert "image rm an old one" in machine.log()


def test_when_nothing_can_be_built_either_nothing_is_changed(machine: Machine) -> None:
    said = machine.images(FAKE_SAYS="Error: no", FAKE_BUILD_FAILS="1")
    assert machine.status == 1
    assert "no images of" in said
    assert machine.here() == {}


def test_only_a_rehearsal_may_name_another_program_or_place(machine: Machine) -> None:
    launch = (PRODUCTION / "launch.sh").read_text()
    refused = launch[launch.index("  for knob in") : launch.index("; do\n    [[ -z")]
    assert "MARKX_PROVING_PROGRAM" in refused
    assert "MARKX_READY_IMAGES" in refused
    script = (PRODUCTION / "ready-images.sh").read_text()
    assert script.count("MARKX_DEPLOY_REHEARSAL") == 1
    # Not even with root's own words on a server that is in use.
    settings = machine.settings.read_text().replace("MARKX_ENV=local", "MARKX_ENV=production")
    machine.settings.write_text(settings)
    said = machine.images(MARKX_READY_IMAGES="localhost:1/other", MARKX_TOOLS_DIR="/proc/nowhere")
    assert "images: BUILT HERE: GitHub's program for the proof could not be fetched" in said
    assert machine.log("asked") == []
    machine.settings.write_text(settings + "MARKX_READY_IMAGES=ghcr.io/somebody\n")
    assert "must be off, or not be there" in machine.images()
    assert machine.status == 1


def test_the_program_is_used_only_when_its_content_is_the_known_one(
    machine: Machine, tmp_path: Path
) -> None:
    """Somebody gives out another file under GitHub's name: it is not started, and not kept."""
    curl = machine.root / "bin" / "curl"
    curl.write_text(
        '#!/usr/bin/env bash\nwhile [[ "$1" != -o ]]; do shift; done; echo bad > "$2"\n'
    )
    curl.chmod(0o755)
    tools = tmp_path / "tools"
    said = machine.images(MARKX_PROVING_PROGRAM="", MARKX_TOOLS_DIR=str(tools))
    assert "program for the proof could not be fetched" in said
    assert list(tools.iterdir()) == []
    # Nor one that was kept, and is another one by now: a damaged file, or somebody's.
    kept = tools / "gh-2.89.0"
    kept.write_text(f"#!/usr/bin/env bash\necho {FROM}/api {CONTENT['api']}\n")
    kept.chmod(0o755)
    machine.git("commit", "-q", "--allow-empty", "-m", "two")
    release = machine.git("rev-parse", "--short=12", "HEAD")
    said = machine.images(release=release, MARKX_PROVING_PROGRAM="", MARKX_TOOLS_DIR=str(tools))
    assert "program for the proof could not be fetched" in said


def test_the_launch_takes_them_before_it_needs_the_first(machine: Machine) -> None:
    launch = (PRODUCTION / "launch.sh").read_text()
    main = launch[launch.index("\nmain() {") :]
    assert main.index("get_the_images") < main.index("get_the_bot_username")
    assert "compose build" not in launch
    deploy = (PRODUCTION / "deploy.sh").read_text()
    assert "compose build" not in deploy
    taking = deploy[deploy.index("\ncmd_deploy() {") :]
    # Before the backup and the migration: a server without images changes nothing.
    assert taking.index("take_images") < taking.index("backup_now") < taking.index("migrate run")


# -- GitHub's side ---------------------------------------------------------------------------


def _workflows() -> dict[str, dict[str, Any]]:
    found = {}
    for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        # YAML reads the word `on` as true.
        found[path.name] = {
            str(key) if key is not True else "on": value
            for key, value in yaml.safe_load(path.read_text()).items()
        }
    return found


def _rights(permissions: Any) -> set[str]:
    if permissions == "write-all":
        return {"packages", "id-token", "attestations", "contents"}
    return {what for what, how in (permissions or {}).items() if how == "write"}


def test_only_one_job_and_only_on_main_may_keep_images() -> None:
    writers = []
    for name, workflow in _workflows().items():
        # Without a line of its own a workflow would have the repository's usual rights.
        assert "permissions" in workflow, name
        assert not _rights(workflow["permissions"]) & {"packages", "id-token", "attestations"}, name
        for job, body in workflow["jobs"].items():
            if _rights(body.get("permissions")) & {"packages", "id-token", "attestations"}:
                writers.append((name, job))
    assert writers == [("images.yml", "keep")]
    images = _workflows()["images.yml"]
    assert images["on"] == {"push": {"branches": ["main"]}}
    keep = images["jobs"]["keep"]
    assert "needs.wait.outputs.passed == 'true'" in keep["if"]
    assert "github.ref == 'refs/heads/main'" in keep["if"]
    # No secret of the repository, and no value of a server.
    words = (ROOT / ".github/workflows/images.yml").read_text()
    assert "secrets." not in words
    assert "MARKX_MEDIA_ORIGIN" not in words
    # Nothing is signed in anywhere while the images are built.
    steps = [step.get("name", "") for step in keep["steps"]]
    assert steps.index("Build") < steps.index("Keep them")
    assert "login" not in keep["steps"][steps.index("Build")]["run"]
    for step in (one for job in images["jobs"].values() for one in job["steps"]):
        assert "uses" not in step or re.search(r"@[0-9a-f]{40}$", step["uses"]), step


def test_what_is_signed_is_what_the_server_asks_for() -> None:
    images = _workflows()["images.yml"]
    script = (PRODUCTION / "ready-images.sh").read_text()
    assert images["env"]["IMAGES"] == FROM
    assert "ready_repository=shumetmamo21-cyber/markx-marketplace\n" in script
    signed = [
        step["with"] for step in images["jobs"]["keep"]["steps"]
        if step.get("uses", "").startswith("actions/attest@")
    ]  # fmt: skip
    assert [one["subject-name"] for one in signed] == [
        "${{ env.IMAGES }}/" + name for name in NAMES
    ]
    assert all(one["push-to-registry"] is True for one in signed)


def test_nothing_of_one_server_is_built_into_the_website() -> None:
    compose = yaml.safe_load((PRODUCTION / "compose.yaml").read_text())
    for service in ("api", "web", "backup"):
        assert "${" not in json.dumps(compose["services"][service]["build"]), service
    docker = (ROOT / "apps/web/Dockerfile").read_text()
    assert not re.search(r"^(ARG|ENV) .*MARKX_MEDIA_ORIGIN", docker, re.MULTILINE)


# -- waiting for the checks ------------------------------------------------------------------

WAIT = runpy.run_path(str(ROOT / ".github/scripts/wait_for_checks.py"))


def _run(
    name: str, status: str = "completed", conclusion: str | None = "success", **more: Any
) -> Any:
    return {"id": hash(name), "name": name, "event": "push", "status": status,
            "conclusion": conclusion if status == "completed" else None, **more}  # fmt: skip


@pytest.mark.parametrize(
    ("runs", "found"),
    [
        ([], None),
        ([_run("Images", "in_progress", id=7)], None),
        ([_run("Browser journeys")], None),  # the run with all other checks is not there yet
        ([_run("CI"), _run("Browser journeys", "in_progress")], None),
        ([_run("CI"), _run("Images", "in_progress", id=7)], True),
        ([_run("CI"), _run("Browser journeys")], True),
        ([_run("CI"), _run("Browser journeys", conclusion="failure")], False),
        ([_run("CI", conclusion="cancelled")], False),
        # A look at the live site by the clock says nothing about the commit.
        ([_run("CI"), _run("Look from outside", conclusion="failure", event="schedule")], True),
    ],
)
def test_the_images_wait_for_every_check_of_the_push(runs: list[Any], found: bool | None) -> None:
    assert WAIT["verdict"](runs, 7) is found


def test_no_answer_is_never_a_yes_and_the_wait_has_an_end() -> None:
    slept: list[float] = []
    answers = iter([OSError("no"), [_run("CI", "queued")], [_run("CI")]])

    def look() -> Any:
        one = next(answers)
        if isinstance(one, Exception):
            raise one
        return one

    assert WAIT["wait"](look, 7, sleep=slept.append, say=lambda _: None) is True
    assert slept == [120, 60, 60]
    slept.clear()
    never = WAIT["wait"](lambda: [_run("CI", "queued")], 7, sleep=slept.append, say=lambda _: None)
    assert never is False
    assert sum(slept) == 2 * 60 * 60
