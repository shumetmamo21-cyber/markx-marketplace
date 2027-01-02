"""The production rehearsal runs in three pieces at the same time, and none of its checks is lost (D-214).

`infra/production/rehearsal/rehearse.sh --piece …` writes down what it checked, and
`.github/scripts/rehearsal_pieces.py` reads the script itself for everything that it checks.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).parents[4]
SCRIPT = REPO / "infra" / "production" / "rehearsal" / "rehearse.sh"
CI = REPO / ".github" / "workflows" / "ci.yml"


def _helper() -> Any:
    path = REPO / ".github" / "scripts" / "rehearsal_pieces.py"
    spec = importlib.util.spec_from_file_location("the_helper_d214", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their own module up
    spec.loader.exec_module(module)
    return module


guard = _helper()

SMALL = """
pieces=(one two)
section "the first"
check "a plain check" true
[[ -n "$x" ]] && pass "$s answers in ${took}s, and says $(cut -c1-9 "$work/a.txt")" || fail "it does not"
section "the second"
refuse "the \\"wrong\\" one is refused ($(( a / (2 + 1) )) times)" false
if x; then pass "one way"; else pass "another way"; fi
# pass "a remark is no check"
"""


def _wrote(
    name: str, sections: list[str], passed: list[str], *failed: str, seconds: int = 600
) -> str:
    lines = [f"piece\t{name}", *(f"section\t{one}" for one in sections)]
    lines += [f"PASS\t{one}" for one in passed] + [f"FAIL\t{one}" for one in failed]
    return "\n".join([*lines, f"whole\t{len(passed)}\t{len(failed)}\t{seconds}"]) + "\n"


FIRST = ["a plain check", "web answers in 3s, and says hello"]
SECOND = ['the "wrong" one is refused (7 times)', "one way", "another way"]


def _good() -> list[Any]:
    return [
        guard.read(_wrote("one", ["the first"], FIRST)),
        guard.read(_wrote("two", ["the second"], SECOND)),
    ]


def _failures(pieces: list[Any], script: str = SMALL) -> str:
    failures: list[str] = guard.check(script, pieces)[0]
    return "\n".join(failures)


def test_it_passes_when_every_check_of_the_script_was_reached() -> None:
    failures, report, warnings = guard.check(SMALL, _good())
    assert (failures, warnings) == ([], [])
    assert report[-1].endswith("the script has 2 sections and 5 places that check something")


@pytest.mark.parametrize("missing", [0, 1])
def test_a_piece_that_did_not_run_is_missed_with_all_that_it_checks(missing: int) -> None:
    there = [_good()[1 - missing]]
    said = _failures(there)
    assert f"the piece {('one', 'two')[missing]!r} is there 0 times, not once" in said
    assert f"this section ran in no piece: {('the first', 'the second')[missing]}" in said
    assert "no piece came to this check: " + ("a plain check", "one way")[missing] in said


def test_a_check_that_no_piece_came_to_is_named() -> None:
    pieces = [_good()[0], guard.read(_wrote("two", ["the second"], SECOND[:2]))]
    assert _failures(pieces) == "no piece came to this check: another way"
    # A new section that belongs to no piece.
    more = SMALL + 'section "the third"\ncheck "something new" true\n'
    said = _failures(_good(), more)
    assert "this section ran in no piece: the third" in said
    assert "no piece came to this check: something new" in said


def test_what_failed_or_was_stopped_is_said() -> None:
    wrong = [_good()[0], guard.read(_wrote("two", ["the second"], SECOND[:1], "the way is closed"))]
    assert _failures(wrong) == "two: the way is closed"
    stopped = _wrote("two", ["the second"], SECOND).rsplit("whole", 1)[0]
    assert _failures([_good()[0], guard.read(stopped)]) == "two did not come to its end"
    assert "there 2 times" in _failures([*_good(), _good()[0]])


def test_a_long_piece_is_a_warning_and_no_failure() -> None:
    pieces = [guard.read(_wrote("one", ["the first"], FIRST, seconds=27 * 60)), _good()[1]]
    failures, _, warnings = guard.check(SMALL, pieces)
    assert failures == []
    assert warnings == ["one needed 27.0 minutes, more than 26"]


@pytest.mark.parametrize(
    "text", ["", "nothing\n", "piece\tone\nwhole\t1\t0\t5\n", "piece\tone\nsomething else\n"]
)
def test_what_does_not_add_up_is_refused(
    text: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "script.sh"
    script.write_text(SMALL)
    (tmp_path / "rehearsal-one.txt").write_text(text)
    assert guard.main(["--script", str(script), "--ran", str(tmp_path)]) == 1
    assert "what rehearsal-one.txt says cannot be read" in capsys.readouterr().out


# -- the real script, and the workflow -------------------------------------------------------------


def test_the_script_has_what_it_had_and_every_section_writes_itself_down() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    pieces, sections, checks = guard.asked_for(text)
    assert pieces == ["server", "launch", "gone"]
    # As many as on main before the pieces (22 and 214), and five more: two for the piece `gone`, and three that said only when they failed.
    assert len(sections) >= 22
    assert len(checks) >= 219
    assert not re.search(r'^\s*echo "== ', text, re.MULTILINE), "a section the guard does not see"
    # Each piece is one block, and nothing that checks stands outside of them.
    blocks = re.findall(r"^if runs_here ([a-z ]+); then$", text, re.MULTILINE)
    assert blocks == ["server", "launch gone", "launch", "gone"]
    outside = re.sub(r"^if runs_here .*?^fi # ", "", text, flags=re.MULTILINE | re.DOTALL)
    assert guard.asked_for(outside)[1:] == ([], [])


def test_the_script_refuses_a_piece_that_there_is_not() -> None:
    for words in (["--piece"], ["--piece", "everything"], ["--piece", "launch gone"]):
        part = SCRIPT.read_text(encoding="utf-8")
        part = part[part.index("pieces=(") : part.index('if [[ "${1:-}" == --crowd ]]')]
        done = subprocess.run(
            ["bash", "-eu", "-c", part, "x", *words], capture_output=True, check=False
        )
        assert done.returncode == 2, words


def test_ci_runs_every_piece_and_its_guard() -> None:
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    job, last = jobs["production-rehearsal"], jobs["production-rehearsal-guard"]
    assert job["strategy"]["matrix"] == {"piece": guard.asked_for(SCRIPT.read_text("utf-8"))[0]}
    assert job["strategy"]["fail-fast"] is False
    assert "continue-on-error" not in str(job) + str(last)
    (run,) = [one for one in job["steps"] if one.get("name") == "Rehearse a deployment"]
    assert run["run"] == (
        "sudo -E infra/production/rehearsal/rehearse.sh --piece ${{ matrix.piece }}"
    )
    assert run["env"] == {
        "MARKX_REHEARSAL_RECORD": "${{ runner.temp }}/rehearsal-${{ matrix.piece }}.txt"
    }
    assert last["needs"] == ["changes", "production-rehearsal"]
    assert last["if"] == "${{ always() && needs.changes.outputs.code == 'true' }}"
    assert last["steps"][-1]["if"] == "always()"
    assert {"production-rehearsal", "production-rehearsal-guard"} <= set(jobs["result"]["needs"])
