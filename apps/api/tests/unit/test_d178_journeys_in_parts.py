"""The browser journeys run in parts at the same time, and none is lost (D-178).

`.github/workflows/journeys.yml` runs them; `.github/scripts/journey_notes.sh` writes down what each part
really ran, and `.github/scripts/journey_parts.py` compares that with the files of `apps/web/e2e`. These
tests keep the promises: every journey runs as often as it should and in one part, a new one that nobody
has given a place makes the guard fail and is told where to write it, the way a journey runs is not
changed by being written down, and the one result fails when a part fails, is stopped or is left out.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).parents[4]
SCRIPTS = REPO / ".github" / "scripts"
WORKFLOW = REPO / ".github" / "workflows" / "journeys.yml"
E2E = REPO / "apps" / "web" / "e2e"


def _helper() -> Any:
    spec = importlib.util.spec_from_file_location("the_helper_d178", SCRIPTS / "journey_parts.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their own module up
    spec.loader.exec_module(module)
    return module


guard = _helper()
WANTED = ["buyer.mjs", "email.mjs", "page-weight.mjs", "rules.mjs", "shop.mjs", "staff.mjs"]


def _part(
    number: int, journeys: list[str], of: int = 3, seconds: int = 60, whole: bool = True
) -> Any:
    lines = [f"part\t{number}\t{of}\t1000"]
    for place, journey in enumerate(journeys):
        began = 1100 + place * seconds
        lines += [f"start\t{began}\t-\te2e/{journey}", f"end\t{began + seconds}\t0\te2e/{journey}"]
    return guard.read("\n".join([*lines, "whole\t9000"] if whole else lines) + "\n")


def _a_good_run() -> list[Any]:
    return [_part(1, WANTED[:3]), _part(2, WANTED[3:4]), _part(3, WANTED[4:])]


def _failures(parts: list[Any], wanted: list[str] = WANTED) -> str:
    failures, _, _ = guard.check(wanted, parts)
    return "\n".join(failures)


# -- the guard -------------------------------------------------------------------------------------


def test_the_guard_passes_when_every_journey_ran_once() -> None:
    failures, report, warnings = guard.check(WANTED, _a_good_run())
    assert failures == []
    assert warnings == []
    assert report[-1] == "6 runs in all; the folder asks for 6"
    assert any(line.startswith("part 2 has the least to do") for line in report)


@pytest.mark.parametrize("lost", WANTED)
def test_a_journey_that_no_part_ran_fails_the_guard_which_says_where_to_write_it(lost: str) -> None:
    parts = _a_good_run()
    for part in parts:
        part.runs = [run for run in part.runs if run.journey != lost]
    said = _failures(parts)
    assert f"{lost} ran in no part" in said
    assert guard.HOW in said
    assert ".github/workflows/journeys.yml" in guard.HOW
    assert "if: matrix.part == N" in guard.HOW


def test_a_journey_that_ran_twice_fails_the_guard() -> None:
    in_two = [_part(1, WANTED[:3]), _part(2, WANTED[3:]), _part(3, ["rules.mjs"])]
    assert "rules.mjs ran 2 times, in part 2 and part 3, not once" in _failures(in_two)
    in_one = [_part(1, WANTED), _part(2, ["shop.mjs", "shop.mjs"]), _part(3, [])]
    assert "shop.mjs ran 3 times, in part 1 and part 2 and part 2, not once" in _failures(in_one)
    # A step without a part runs in all of them.
    everywhere = _a_good_run()
    for part in everywhere:
        part.runs += _part(part.number, ["new.mjs"]).runs
    said = _failures(everywhere, [*WANTED, "new.mjs"])
    assert "new.mjs ran 3 times" in said
    assert guard.HOW in said


@pytest.mark.parametrize("missing", [1, 2, 3])
def test_a_part_that_did_not_run_fails_the_guard(missing: int) -> None:
    parts = [part for part in _a_good_run() if part.number != missing]
    assert f"part {missing} of 3 did not run: it wrote nothing down" in _failures(parts)
    # And when the journeys were all run by the others.
    others = [number for number in (1, 2, 3) if number != missing]
    parts = [_part(others[0], WANTED), _part(others[1], [])]
    assert f"part {missing} of 3 did not run" in _failures(parts)


def test_no_part_at_all_two_of_one_and_parts_that_disagree_fail_the_guard() -> None:
    assert "the journeys did not run" in _failures([])
    assert "part 1 is there 2 times" in _failures([*_a_good_run(), _part(1, [])])
    assert "do not agree" in _failures([*_a_good_run()[:2], _part(3, WANTED[4:], of=4)])


def test_a_journey_that_failed_or_never_ended_fails_the_guard_whatever_its_step_said() -> None:
    parts = _a_good_run()
    parts[1].runs[0].end = 1
    assert "rules.mjs FAILED (exit 1), in part 2" in _failures(parts)
    parts[1].runs[0].end = parts[1].runs[0].ended = None
    assert "rules.mjs began and did not end, in part 2" in _failures(parts)


@pytest.mark.parametrize("ran", [[], WANTED[4:5], WANTED[4:]])
def test_a_part_that_stopped_fails_the_guard_which_sends_nobody_to_look_for_a_place(
    ran: list[str],
) -> None:
    """Also when no journey failed: a step before, between or after them did. What could not run
    after it has its place, and must not be written down a second time."""
    parts = [*_a_good_run()[:2], _part(3, ran, whole=False)]
    failures, report, _ = guard.check(WANTED, parts)
    said = "\n".join(failures)
    assert "part 3 did not come to its end" in said
    assert ("staff.mjs ran in no part" in said) == ("staff.mjs" not in ran)
    assert ("repair that one first" in said) == (ran != WANTED[4:])
    assert guard.HOW not in said
    assert not any("has the least to do" in line for line in report)


def test_what_the_guard_does_not_know_fails_it() -> None:
    parts = _a_good_run()
    parts[0].runs += _part(1, ["main-journeys.mjs"]).runs
    assert "main-journeys.mjs ran in part 1, and is no journey that a part runs" in _failures(parts)


def test_a_long_part_gets_a_warning_and_no_failure() -> None:
    parts = [_part(1, WANTED[:3], seconds=400), *_a_good_run()[1:]]
    failures, _, warnings = guard.check(WANTED, parts)
    assert failures == []
    assert len(warnings) == 1
    assert warnings[0].startswith("part 1 needed 21.7 minutes, more than 20")


@pytest.mark.parametrize(
    "text",
    [
        "start\t1\t-\te2e/buyer.mjs",
        "part\t0\t3\t1000",
        "part\t1\t3\t1000\nend\t1\t0\te2e/buyer.mjs",
        "part\t1\t3\t1000\nstart\t1\t-\te2e/buyer.mjs\nend\t2\t0\te2e/shop.mjs",
        "part\t1\t3\t1000\nstart\t1\t-\te2e/buyer.mjs\nend\t2\t0\te2e/buyer.mjs\nend\t3\t0\te2e/buyer.mjs",
        "part\t1\t3\t1000\nsomething else",
        "part\t1\t3\t1000\nwhole",
    ],
)
def test_what_does_not_add_up_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r".+"):
        guard.read(text)


def test_an_empty_or_broken_note_fails_the_guard(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "part-1.txt").write_text("")
    assert guard.main(["--journeys", str(E2E), "--ran", str(tmp_path)]) == 1
    assert "what part-1.txt says cannot be read" in capsys.readouterr().out
    # And so does nothing at all, when no part kept anything.
    assert guard.main(["--journeys", str(E2E), "--ran", str(tmp_path / "nothing")]) == 1
    assert "the journeys did not run" in capsys.readouterr().out


# -- every file of the folder is a journey, unless the guard names it --------------------------------


def test_the_files_that_are_no_journeys_are_what_their_names_say() -> None:
    sources = {path.name: path.read_text(encoding="utf-8") for path in E2E.glob("*.mjs")}
    assert set(sources) >= guard.TOOLS | guard.BESIDE | set(guard.WORDS)
    for tool in guard.TOOLS:
        assert f"from './{tool}'" in "".join(sources[name] for name in sources if name != tool)
        assert "process.exit" not in sources[tool], f"{tool} runs by itself"
    # The other way round: nothing that others share is taken for a journey.
    shared = {name for text in sources.values() for name in re.findall(r"from '\./(.+?)'", text)}
    assert shared == guard.TOOLS
    # The one that no part runs: the three jobs beside the parts do.
    beside = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["main-journeys"]
    for name in guard.BESIDE:
        assert any(f"node e2e/{name}" in step.get("run", "") for step in beside["steps"])


def test_a_new_file_is_a_journey_from_its_first_moment(tmp_path: Path) -> None:
    (tmp_path / "shop").mkdir()
    for name in (
        "a11y.mjs",
        "main-journeys.mjs",
        "telegram-connection.mjs",
        "brand-new.mjs",
        "shop/deep.ts",
        "README.md",
    ):
        (tmp_path / name).touch()
    assert guard.wanted(tmp_path) == [
        "brand-new.mjs", "shop/deep.ts", "telegram-connection.mjs off", "telegram-connection.mjs on",
    ]  # fmt: skip


# -- the workflow ----------------------------------------------------------------------------------


def _jobs() -> dict[str, Any]:
    jobs: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    return jobs


def _runs_in(step: dict[str, Any], part: int) -> bool:
    """Whether GitHub runs this step in this part when all before it passed."""
    said = str(step.get("if", "always()"))
    one = r"matrix\.part == \d"
    readable = rf"always\(\)|(always\(\) && )?({one}|\({one}( \|\| {one})+\))"
    assert re.fullmatch(readable, said), f"a condition this test cannot read: {said}"
    numbers = re.findall(r"== (\d)", said)
    return not numbers or str(part) in numbers


def _journeys_of(part: int) -> list[str]:
    return [
        guard.named(command)
        for step in _jobs()["journeys"]["steps"]
        if _runs_in(step, part)
        for command in re.findall(r"node (e2e/[^\n)]+)", step.get("run", ""))
    ]


def test_every_journey_has_its_place_in_the_workflow() -> None:
    """What the guard finds after the parts have run, found here before they do."""
    numbers = _jobs()["journeys"]["strategy"]["matrix"]["part"]
    assert numbers == list(range(1, len(numbers) + 1))
    planned = [journey for part in numbers for journey in _journeys_of(part)]
    assert sorted(planned) == sorted(guard.wanted(E2E)), guard.HOW


def test_what_belongs_together_stands_together_and_in_its_order() -> None:
    first, second, _, last = (_journeys_of(part) for part in (1, 2, 3, 4))
    assert first[0] == "page-weight.mjs"  # weighed on the untouched demo data
    assert first[-1] == "turnstile-widget.mjs"  # the site is served with a site key from then on
    # It opens an order, a listing, a bill and the rules only when there is one (D-178).
    assert last[-1] == "every-page-a11y.mjs"
    before = last[:-1]
    for journey in (
        "buyer-journey", "staff-journey", "admin-queues", "shop-screens", "setup-and-account",
        "release1-d107", "own-listing", "staff-on-a-phone", "digital-download", "small-repairs",
        "ask-the-shop", "fair-bills", "shop-pays-its-bill", "telegram-off", "rules",
        "amharic-reading",
    ):  # fmt: skip
        assert f"{journey}.mjs" in before, journey
    assert before.index("one-sitting.mjs") < before.index("browsing.mjs")
    # It reads how many rules are published and how many corrections wait.
    assert before.index("before-customers.mjs") > before.index("amharic-reading.mjs")
    # The pages it weighs and measures hold what these left at the same shop.
    for journey in ("rider-link", "every-order", "digital-paying", "after-delivery"):
        assert second.index(f"{journey}.mjs") < second.index("account-and-seller-centre.mjs")
    assert second.index("guest-checkout.mjs") < second.index("after-delivery.mjs")
    # No new shop can apply without accepting rules that are published.
    assert before.index("fair-bills.mjs") < before.index("rules.mjs")


def _settings_of_each(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """With which settings each journey runs, when these steps run one after another: its own, those
    the API was last started with, and what was last switched in the database."""
    api: dict[str, str] = {}
    switched: dict[str, str] = {}
    found: dict[str, Any] = {}
    for step in steps:
        run, own = step.get("run", ""), dict(step.get("env", {}))
        if "$COMPOSE up -d --wait api" in run:
            api = own
        switched |= dict(re.findall(r"set_setting\(db, '([\w.]+)', (True|False)\)", run))
        for command in re.findall(r"node (e2e/[^\n)]+)", run):
            found[guard.named(command)] = (own, dict(api), dict(switched))
    return found


def test_every_journey_finds_the_settings_it_found_when_all_ran_one_after_another() -> None:
    """Telegram, SMS and email are switched on and off for some: the step that does it stands in the
    same part, and so does the one that puts it back."""
    steps = _jobs()["journeys"]["steps"]
    together = _settings_of_each(steps)
    assert together["telegram-sign-in.mjs"][1]["MARKX_SMS_PROVIDER"] == "off"
    assert "MARKX_EMAIL_ADDRESS" in together["keep-order.mjs"][1]
    assert together["every-page-a11y.mjs"][1] == {}
    question = "auth.telegram_ask_before_new_account"
    for part in _jobs()["journeys"]["strategy"]["matrix"]["part"]:
        for journey, settings in _settings_of_each([s for s in steps if _runs_in(s, part)]).items():
            own, api, switched = together[journey]
            assert settings[:2] == (own, api), f"{journey}, in part {part}"
            # MarkX asks first, unless it was switched off and not on again.
            assert settings[2].get(question, "True") == switched.get(question, "True"), journey


def test_every_part_starts_everything_fresh_and_keeps_what_it_made() -> None:
    job = _jobs()["journeys"]
    assert job["strategy"]["fail-fast"] is False
    assert set(job["strategy"]) == {"fail-fast", "matrix"}
    assert set(job["strategy"]["matrix"]) == {"part"}
    assert "continue-on-error" not in str(job)
    names = [step.get("name", "") for step in job["steps"]]
    start = names.index("Page weight")
    assert all("if" not in step for step in job["steps"][:start])
    kept = [step for step in job["steps"] if "upload-artifact" in step.get("uses", "")]
    assert [step["with"]["name"] for step in kept] == [
        "journeys-part-${{ matrix.part }}", "journeys-ran-${{ matrix.part }}",
    ]  # fmt: skip
    assert all(step["if"] == "always()" for step in kept)
    # Its last word stands after its last journey, and is not said when anything before it failed.
    (word,) = [n for n, name in enumerate(names) if name == "This part came to its end"]
    assert "if" not in job["steps"][word]
    assert not any("node e2e/" in step.get("run", "") for step in job["steps"][word:])
    assert all(step.get("if") == "always()" for step in job["steps"][word + 1 :])


def _result(parts: str) -> int:
    """The last step of the last job, run with this result of the parts."""
    job = _jobs()["journeys-result"]
    assert job["needs"] == "journeys"
    assert job["if"] == "always()"
    assert "continue-on-error" not in str(job)
    assert all(step.get("if") == "always()" for step in job["steps"][2:])
    (step,) = [step for step in job["steps"] if step.get("name") == "Every part passed"]
    assert step["env"] == {"PARTS": "${{ needs.journeys.result }}"}
    env = {"PATH": os.environ["PATH"], "PARTS": parts}
    return subprocess.run(["bash", "-e", "-c", step["run"]], env=env, check=False).returncode


def test_the_one_result_passes_only_when_every_part_passed() -> None:
    """GitHub gives the parts one result together: `failure` when any part failed, `cancelled` when any
    was stopped (the time limit too), `skipped` when none ran."""
    assert _result("success") == 0
    for ended in ("failure", "cancelled", "skipped", ""):
        assert _result(ended) == 1, ended


def test_the_guard_runs_after_the_parts_whatever_became_of_them() -> None:
    steps = _jobs()["journeys-result"]["steps"]
    (fetched,) = [step for step in steps if "download-artifact" in step.get("uses", "")]
    assert fetched["with"] == {
        "pattern": "journeys-ran-*", "path": "${{ runner.temp }}/ran", "merge-multiple": True,
    }  # fmt: skip
    (compared,) = [step for step in steps if "journey_parts.py" in step.get("run", "")]
    assert compared["run"] == (
        'python3 .github/scripts/journey_parts.py --journeys apps/web/e2e --ran "$RUNNER_TEMP/ran"'
    )
    assert compared["if"] == "always()"


def test_the_three_sentences_stand_at_the_top_and_a_change_of_the_helper_starts_the_journeys() -> (
    None
):
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.startswith("# HOW A NEW JOURNEY GETS ITS PLACE")
    assert "if: matrix.part == N" in text.split("\n#\n", 1)[0]
    # yaml reads the key `on` as True.
    starts = yaml.safe_load(text)[True]
    for event in ("pull_request", "push"):
        assert ".github/scripts/journey_*" in starts[event]["paths"]


# -- writing it down changes nothing of a journey ----------------------------------------------------


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """A folder like apps/web, and a `node` that prints what it was given and ends as it is told."""
    (tmp_path / "web" / "e2e").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "node"
    fake.write_text('#!/bin/sh\necho "node $*"\nenv | grep -c BASH_ENV\nexit "${END:-0}"\n')
    fake.chmod(0o755)
    return tmp_path


def _bash(site: Path, script: str, **env: str) -> tuple[int, str, list[list[str]]]:
    """A step as GitHub runs one after "This part writes down what it runs"."""
    notes = {
        "JOURNEYS_RAN": str(site / "part-1.txt"),
        "BASH_ENV": str(SCRIPTS / "journey_notes.sh"),
    }
    return _step(site, script, notes | env)


def _step(site: Path, script: str, env: dict[str, str]) -> tuple[int, str, list[list[str]]]:
    path = f"{site / 'bin'}:{os.environ['PATH']}"
    done = subprocess.run(
        ["bash", "-e", "-c", script], cwd=site / "web", env={"PATH": path, **env},
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    ran = Path(env["JOURNEYS_RAN"])
    lines = ran.read_text().splitlines() if ran.exists() else []
    return done.returncode, done.stdout, [line.split("\t") for line in lines]


def test_a_journey_runs_with_the_same_words_and_is_written_down(site: Path) -> None:
    code, out, lines = _bash(site, 'node e2e/buyer.mjs "/tmp/two words" on\necho after')
    assert code == 0
    # The very words, no setting of the notes left in its environment, and the step goes on.
    assert out == "node e2e/buyer.mjs /tmp/two words on\n0\nafter\n"
    assert [[line[0], line[2], line[3]] for line in lines] == [
        ["start", "-", "e2e/buyer.mjs /tmp/two words on"],
        ["end", "0", "e2e/buyer.mjs /tmp/two words on"],
    ]


def test_a_journey_that_fails_fails_its_step_as_before(site: Path) -> None:
    for script in (
        "node e2e/buyer.mjs\necho after",
        "(cd . && node e2e/buyer.mjs)\necho after",
        "cd e2e && cd .. && node e2e/buyer.mjs\necho after",
    ):
        code, out, lines = _bash(site, script, END="7")
        assert code == 7
        assert "after" not in out
        assert lines[-1][0] == "end"
        assert lines[-1][2:] == ["7", "e2e/buyer.mjs"]


def test_two_journeys_of_one_step_are_both_written_down_and_nothing_else_is(site: Path) -> None:
    script = (
        "node other.mjs\n(cd ../web && node e2e/a.mjs)\n(cd ../web && node ./e2e/b.mjs x)\nnode -v"
    )
    code, out, lines = _bash(site, script)
    assert code == 0
    assert out.count("node ") == 4
    assert [line[3] for line in lines if line[0] == "end"] == ["e2e/a.mjs", "./e2e/b.mjs x"]


def test_the_notes_of_real_steps_satisfy_the_guard(
    site: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The workflow's own first and last word of a part, what it gives to the steps between them, the
    notes and the guard fit together."""
    runs = {step.get("name"): step.get("run") for step in _jobs()["journeys"]["steps"]}
    first, last = runs["This part writes down what it runs"], runs["This part came to its end"]
    for name in ("one.mjs", "two.mjs", "telegram-connection.mjs"):
        (site / "web" / "e2e" / name).touch()
    telegram = (
        'node e2e/telegram-connection.mjs off "$PWD"\nnode e2e/telegram-connection.mjs on "$PWD"'
    )
    for part, script in ((1, "node e2e/one.mjs"), (2, "node e2e/two.mjs"), (3, telegram)):
        github_env = site / f"env-{part}"
        written = first.replace("${{ matrix.part }}", str(part))
        written = written.replace("${{ strategy.job-total }}", "3")
        env = {
            "PATH": os.environ["PATH"], "RUNNER_TEMP": str(site), "GITHUB_ENV": str(github_env),
            "GITHUB_WORKSPACE": str(REPO),
        }  # fmt: skip
        subprocess.run(["bash", "-e", "-c", written], env=env, check=True)
        # Nothing but what the workflow itself hands on.
        handed_on = dict(line.split("=", 1) for line in github_env.read_text().splitlines())
        assert _step(site, script, handed_on)[0] == 0
        assert _step(site, last, handed_on)[0] == 0
    arguments = ["--journeys", str(site / "web" / "e2e"), "--ran", str(site / "ran")]
    assert guard.main(arguments) == 0
    assert "Every journey ran as often as it should, and passed." in capsys.readouterr().out
    (site / "web" / "e2e" / "three.mjs").touch()
    assert guard.main(arguments) == 1
    said = capsys.readouterr().out
    assert "three.mjs ran in no part" in said
    assert guard.HOW in said
