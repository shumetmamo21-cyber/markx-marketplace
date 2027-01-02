"""The API tests run in parts at the same time, and none is lost (D-125).

GitHub stops a job after 30 minutes, and the tests, run one after another in
one job, had grown to that. `.github/scripts/api_test_parts.py` deals the test
files out to the parts and is the guard that compares pytest's own list of
every test with what the parts really ran; `.github/workflows/ci.yml` runs
both. These tests keep the three promises: every test runs exactly once, a new
test file joins a part by itself, and "CI result" fails when a part fails, is
stopped or is skipped.
"""

from __future__ import annotations

import importlib.util
import json
import os
import random
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).parents[4]
SCRIPTS = REPO / ".github" / "scripts"
CI = REPO / ".github" / "workflows" / "ci.yml"


def _helper() -> Any:
    spec = importlib.util.spec_from_file_location("the_helper_d125", SCRIPTS / "api_test_parts.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


parts = _helper()

# A small suite: file name and number of tests.
SIZES = {"cart": 7, "orders": 30, "search": 12, "auth": 3, "backup": 5, "sellers": 19, "money": 1}


def _tests(sizes: dict[str, int] = SIZES) -> list[str]:
    return [
        f"tests/api/test_{name}.py::test_{n}" for name, size in sizes.items() for n in range(size)
    ]


def _file(name: str) -> str:
    return f"tests/api/test_{name}.py"


# -- the rule that deals the files out -----------------------------------------


def test_a_file_runs_whole_in_one_part_and_every_part_has_work() -> None:
    part_of = parts.split(_tests(), {}, 4)
    assert set(part_of) == {_file(name) for name in SIZES}
    assert set(part_of.values()) == {1, 2, 3, 4}


def test_a_new_test_file_joins_a_part_by_itself() -> None:
    measured = {_file(name): {"tests": size, "seconds": size * 2.0} for name, size in SIZES.items()}
    new = "tests/api/test_d124_checkout.py"
    part_of = parts.split([*_tests(), f"{new}::test_a", f"{new}::test_b"], measured, 4)
    assert part_of[new] in {1, 2, 3, 4}
    assert set(part_of) == {*measured, new}
    # Never measured at all, every file is a new one, and still has its part.
    assert set(parts.split(_tests(), {}, 3).values()) == {1, 2, 3}


def test_the_parts_take_about_the_same_time() -> None:
    seconds = {"cart": 40.0, "orders": 300.0, "search": 90.0, "auth": 10.0, "backup": 280.0}
    seconds |= {"sellers": 150.0, "money": 1.0}
    measured = {_file(n): {"tests": SIZES[n], "seconds": s} for n, s in seconds.items()}
    part_of = parts.split(_tests(), measured, 3)
    work = Counter[int]()
    for name, time in seconds.items():
        work[part_of[_file(name)]] += int(time)
    assert sum(work.values()) == 871
    # No part waits for another longer than the longest file takes.
    assert max(work.values()) - min(work.values()) <= 300
    assert max(work.values()) <= 320


def test_tests_added_to_a_file_since_it_was_measured_count_too() -> None:
    measured = {
        _file("cart"): {"tests": 10, "seconds": 10.0},
        _file("orders"): {"tests": 5, "seconds": 20.0},
        _file("search"): {"tests": 5, "seconds": 15.0},
    }
    grown = _tests({"cart": 30, "orders": 5, "search": 5})  # cart: three times its tests
    part_of = parts.split(grown, measured, 2)
    assert part_of[_file("cart")] != part_of[_file("orders")]
    assert part_of[_file("orders")] == part_of[_file("search")]


def test_every_job_reaches_the_same_answer() -> None:
    """Each part is a job that works the split out alone."""
    measured = {_file("orders"): {"tests": 30, "seconds": 61.5}}
    tests = _tests()
    expected = parts.split(tests, measured, 4)
    for seed in range(5):
        shuffled = tests[:]
        random.Random(seed).shuffle(shuffled)  # noqa: S311 (an order, not a secret)
        assert parts.split(shuffled, measured, 4) == expected


def test_the_timings_on_github_name_only_files_and_what_was_measured() -> None:
    files = parts.read_timings()
    assert files, "api-test-timings.json is missing or empty"
    for file, entry in files.items():
        assert file.startswith("tests/"), file
        assert file.endswith(".py"), file
        assert set(entry) == {"tests", "seconds"}, file
        assert entry["tests"] >= 1, file
        assert entry["seconds"] >= 0, file


# -- the guard -----------------------------------------------------------------


def _record(part: int, of: int, share: list[str], given: list[str]) -> dict[str, Any]:
    ran = [{"test": test, "outcome": "passed", "seconds": 0.5} for test in share]
    return {
        "part": part,
        "of": of,
        "exit": 0,
        "seconds": 240.0,
        "given": list(given),
        "share": list(share),
        "ran": ran,
    }


def _a_good_run(of: int = 4) -> tuple[list[str], list[dict[str, Any]]]:
    tests = _tests()
    part_of = parts.split(tests, {}, of)
    records = [
        _record(k, of, [t for t in tests if part_of[parts.file_of(t)] == k], tests)
        for k in range(1, of + 1)
    ]
    return tests, records


def _part_with(records: list[dict[str, Any]], test: str) -> dict[str, Any]:
    return next(record for record in records if test in record["share"])


def test_the_guard_passes_when_every_test_ran_exactly_once() -> None:
    tests, records = _a_good_run()
    failures, report, warnings = parts.check(tests, records, 30)
    assert failures == []
    assert warnings == []
    assert (
        report[-1]
        == f"all 4 parts together: {len(tests)} tests ran ({len(tests)} passed); the full list has {len(tests)}"
    )


def test_a_test_left_out_fails_the_guard() -> None:
    lost = "tests/api/test_orders.py::test_7"
    # The part had it in its share and did not run it.
    tests, records = _a_good_run()
    record = _part_with(records, lost)
    record["ran"] = [entry for entry in record["ran"] if entry["test"] != lost]
    failures, _, _ = parts.check(tests, records)
    assert any(
        "did not run 1 test of its share" in failure and lost in failure for failure in failures
    )
    assert any("ran in no part" in failure and lost in failure for failure in failures)
    # No part had it in its share: the split itself lost it.
    tests, records = _a_good_run()
    record = _part_with(records, lost)
    record["share"].remove(lost)
    record["ran"] = [entry for entry in record["ran"] if entry["test"] != lost]
    failures, _, _ = parts.check(tests, records)
    assert len(failures) == 1
    assert "1 test of the full list ran in no part" in failures[0]
    assert lost in failures[0]
    # Every part was told to leave it out (`--deselect`, `-k`): nobody was given it.
    tests, records = _a_good_run()
    for record in records:
        record["given"].remove(lost)
        if lost in record["share"]:
            record["share"].remove(lost)
            record["ran"] = [entry for entry in record["ran"] if entry["test"] != lost]
    failures, _, _ = parts.check(tests, records)
    assert sum("was not given 1 test of the full list" in failure for failure in failures) == 4
    assert any("ran in no part" in failure for failure in failures)


def test_a_test_that_ran_twice_fails_the_guard() -> None:
    twice = "tests/api/test_cart.py::test_0"
    # In two parts.
    tests, records = _a_good_run()
    other = next(record for record in records if twice not in record["share"])
    other["share"].append(twice)
    other["ran"].append({"test": twice, "outcome": "passed", "seconds": 0.5})
    failures, _, _ = parts.check(tests, records)
    assert len(failures) == 1
    assert failures[0].startswith("a test ran 2 times, in part ")
    assert failures[0].endswith(twice)
    # Twice in its own part.
    tests, records = _a_good_run()
    _part_with(records, twice)["ran"].append({"test": twice, "outcome": "passed", "seconds": 0.5})
    failures, _, _ = parts.check(tests, records)
    assert any(
        "more often than its share says" in failure and twice in failure for failure in failures
    )
    assert any(failure.startswith("a test ran 2 times, in part ") for failure in failures)


def test_a_part_that_did_not_run_fails_the_guard() -> None:
    # It left no record: stopped at the time limit, cancelled, or never started.
    tests, records = _a_good_run()
    failures, _, _ = parts.check(tests, [record for record in records if record["part"] != 3])
    assert "part 3 of 4 did not run to its end: it left no record" in failures
    assert any("ran in no part" in failure for failure in failures)
    # No part ran at all.
    failures, _, _ = parts.check(tests, [])
    assert failures == ["no part left a record: the tests did not run"]
    # pytest gave up before the end (2: interrupted; 3: broken; 5: nothing to run).
    for status in (2, 3, 4, 5):
        tests, records = _a_good_run()
        records[1]["exit"] = status
        failures, _, _ = parts.check(tests, records)
        assert failures == [
            f"part 2 of 4 did not run to its end: pytest ended with status {status}"
        ]
    # It could not even collect the tests.
    tests, records = _a_good_run()
    records[0] |= {"given": None, "share": [], "ran": [], "exit": 2}
    failures, _, _ = parts.check(tests, records)
    assert "part 1 of 4 collected no tests at all" in failures
    # Two jobs took the same part, or the parts disagree how many there are.
    tests, records = _a_good_run()
    records[3]["part"] = 1
    failures, _, _ = parts.check(tests, records)
    assert "two records say they are part 1" in failures
    assert "part 4 of 4 did not run to its end: it left no record" in failures
    tests, records = _a_good_run()
    records[0]["of"] = 5
    failures, _, _ = parts.check(tests, records)
    assert "the parts do not agree how many parts there are: [4, 5]" in failures
    assert "part 5 of 5 did not run to its end: it left no record" in failures


def test_a_part_that_saw_other_tests_fails_the_guard() -> None:
    tests, records = _a_good_run()
    stranger = "tests/api/test_cart.py::test_nobody_listed"
    records[2]["given"].append(stranger)
    failures, _, _ = parts.check(tests, records)
    assert len(failures) == 1
    assert "part 3 of 4 was given 1 test the full list does not have" in failures[0]
    # And one that ran without being in the list.
    records[2]["share"].append(stranger)
    records[2]["ran"].append({"test": stranger, "outcome": "passed", "seconds": 0.5})
    failures, _, _ = parts.check(tests, records)
    assert any("1 test ran that the full list does not have" in failure for failure in failures)


def test_a_test_that_failed_or_was_skipped_did_run() -> None:
    """The part's own job reports a failed test, and "CI result" with it; the
    guard only says whether every test ran."""
    tests, records = _a_good_run()
    records[0]["ran"][0]["outcome"] = "failed"
    records[0]["exit"] = 1
    records[1]["ran"][0]["outcome"] = "skipped"
    failures, report, _ = parts.check(tests, records)
    assert failures == []
    assert f"({len(tests) - 2} passed, 1 skipped, 1 failed)" in report[-2]
    assert report[-1] == f"skipped: {records[1]['ran'][0]['test']}"


def test_the_guard_warns_when_a_part_needs_more_than_half_of_the_limit() -> None:
    tests, records = _a_good_run()
    records[2]["seconds"] = 15 * 60 + 1
    failures, _, warnings = parts.check(tests, records, 30)
    assert failures == []
    assert len(warnings) == 1
    assert warnings[0].startswith(
        "part 3 of 4 needed 15.0 minutes, more than half of the limit of 30"
    )
    records[2]["seconds"] = 15 * 60
    assert parts.check(tests, records, 30)[2] == []


def test_the_full_list_is_read_as_pytest_prints_it_or_refused() -> None:
    printed = (
        "tests/api/test_cart.py::test_a\n"
        "tests/api/test_cart.py::test_b[one two-ስም]\n"
        "tests/unit/test_money.py::test_c\n"
        "\n"
        "3 tests collected in 0.12s\n"
    )
    assert parts.read_full_list(printed) == [
        "tests/api/test_cart.py::test_a",
        "tests/api/test_cart.py::test_b[one two-ስም]",
        "tests/unit/test_money.py::test_c",
    ]
    with pytest.raises(ValueError, match="names 2"):
        parts.read_full_list(printed.replace("tests/unit/test_money.py::test_c\n", ""))
    with pytest.raises(ValueError, match="count of the tests"):
        parts.read_full_list(printed.replace("3 tests collected in 0.12s\n", ""))
    with pytest.raises(ValueError, match="names 0"):
        parts.read_full_list("\n0 tests collected in 0.01s\n")
    # An error while collecting ends the list another way.
    broken = "tests/api/test_cart.py::test_a\n\nERROR tests/api/test_orders.py\n1 test collected, 1 error in 0.2s\n"
    with pytest.raises(ValueError, match="count of the tests"):
        parts.read_full_list(broken)


# -- pytest itself, with the helper, on a small suite of its own ----------------

FAILING = "def test_that_fails():\n    assert 1 + 1 == 3\n"
TELLS = (
    "import os\n"
    "from pathlib import Path\n"
    "def test_tells():\n"
    "    Path(os.environ['TOLD']).write_text(repr(os.environ.get('PYTHONPATH')))\n"
)


@pytest.fixture
def suite(tmp_path: Path) -> Path:
    """Six test files with 21 tests, one of them skipped."""
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n")
    folder = tmp_path / "tests"
    folder.mkdir()
    for name, size in (("a", 3), ("b", 1), ("c", 6), ("d", 2), ("e", 4), ("f", 5)):
        tests = "".join(f"def test_{name}_{n}():\n    assert True\n" for n in range(size))
        if name == "e":
            tests = "import pytest\n" + tests.replace(
                "def test_e_2", "@pytest.mark.skip(reason='for the count')\ndef test_e_2"
            )
        (folder / f"test_{name}.py").write_text(tests)
    return tmp_path


def _pytest(suite: Path, *arguments: str, **environment: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *arguments],
        cwd=suite,
        env={**os.environ, "PYTHONPATH": str(SCRIPTS), **environment},
        capture_output=True,
        text=True,
        check=False,
    )


def _run_in_parts(suite: Path, of: int, *arguments: str) -> list[subprocess.CompletedProcess[str]]:
    return [
        _pytest(
            suite, "-p", "api_test_parts", "--part", f"{k}/{of}",
            "--part-record", str(suite / "records" / f"part-{k}.json"), *arguments,
        )
        for k in range(1, of + 1)
    ]  # fmt: skip


def _guard(suite: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """The guard as CI runs it: pytest's own full list, then `check`."""
    listed = _pytest(suite, "--collect-only")
    assert listed.returncode == 0, listed.stdout
    (suite / "full.txt").write_text(listed.stdout)
    status = parts.main(
        ["check", "--full-list", str(suite / "full.txt"), "--records", str(suite / "records")]
    )
    return status, capsys.readouterr().out


def test_pytest_runs_every_test_exactly_once_across_the_parts(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runs = _run_in_parts(suite, 3)
    assert [run.returncode for run in runs] == [0, 0, 0], [run.stdout for run in runs]
    for k, run in enumerate(runs, start=1):
        assert f"part {k} of 3: 2 of 6 test files, " in run.stdout
        assert "deselected" in run.stdout
    records = parts.read_records(suite / "records")
    ran = [entry["test"] for record in records for entry in record["ran"]]
    assert len(ran) == len(set(ran)) == 21
    # A file runs whole in one part.
    for record in records:
        files = {parts.file_of(test) for test in record["share"]}
        assert all(
            parts.file_of(t) not in files for r in records if r is not record for t in r["share"]
        )
    status, said = _guard(suite, capsys)
    assert status == 0, said
    assert "all 3 parts together: 21 tests ran (20 passed, 1 skipped); the full list has 21" in said
    assert "skipped: tests/test_e.py::test_e_2" in said
    assert "Every test of the full list ran exactly once, in exactly one part." in said


def test_a_new_test_file_runs_without_anybody_listing_it(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (suite / "tests" / "test_new.py").write_text("def test_new():\n    assert True\n")
    runs = _run_in_parts(suite, 3)
    assert [run.returncode for run in runs] == [0, 0, 0]
    records = parts.read_records(suite / "records")
    assert sum("tests/test_new.py::test_new" in record["share"] for record in records) == 1
    status, said = _guard(suite, capsys)
    assert status == 0, said
    assert "22 tests ran" in said


def test_a_test_left_out_of_the_parts_fails_the_guard_though_every_part_passes(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runs = _run_in_parts(suite, 3, "--deselect", "tests/test_c.py::test_c_4")
    assert [run.returncode for run in runs] == [0, 0, 0]
    status, said = _guard(suite, capsys)
    assert status == 1
    assert "The API tests did NOT each run exactly once:" in said
    assert "was not given 1 test of the full list:\n      tests/test_c.py::test_c_4" in said
    assert "1 test of the full list ran in no part:\n      tests/test_c.py::test_c_4" in said


def test_a_part_that_did_not_run_fails_the_guard_on_the_real_records(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _run_in_parts(suite, 3)
    (suite / "records" / "part-2.json").unlink()
    status, said = _guard(suite, capsys)
    assert status == 1
    assert "part 2 of 3 did not run to its end: it left no record" in said
    assert "tests of the full list ran in no part" in said


def test_a_failing_test_fails_its_part_and_is_written_down(
    suite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (suite / "tests" / "test_g.py").write_text(FAILING)
    runs = _run_in_parts(suite, 3)
    assert sorted(run.returncode for run in runs) == [0, 0, 1]
    failed = next(run for run in runs if run.returncode == 1)
    assert "tests/test_g.py::test_that_fails" in failed.stdout
    records = parts.read_records(suite / "records")
    outcomes = Counter(entry["outcome"] for record in records for entry in record["ran"])
    assert outcomes == {"passed": 20, "skipped": 1, "failed": 1}
    assert sorted(record["exit"] for record in records) == [0, 0, 1]
    status, said = _guard(suite, capsys)
    assert status == 0, said  # it ran; its part's job is what fails
    assert "(20 passed, 1 skipped, 1 failed)" in said


def test_the_tests_find_the_environment_as_it_was_before_the_parts(suite: Path) -> None:
    """PYTHONPATH is how pytest finds the helper; no test, and no program a
    test starts, sees it."""
    (suite / "tests" / "test_tells.py").write_text(TELLS)
    told = suite / "told.txt"
    run = _pytest(suite, "-p", "api_test_parts", "--part", "1/1", TOLD=str(told))
    assert run.returncode == 0, run.stdout
    assert told.read_text() == "None"
    elsewhere = str(suite / "elsewhere")
    both = os.pathsep.join([str(SCRIPTS), elsewhere])
    run = _pytest(suite, "-p", "api_test_parts", "--part", "1/1", TOLD=str(told), PYTHONPATH=both)
    assert run.returncode == 0, run.stdout
    assert told.read_text() == repr(elsewhere)


def test_a_part_that_does_not_exist_is_refused(suite: Path) -> None:
    for wrong in ("5/4", "0/4", "2", "a/b", "1/0"):
        run = _pytest(suite, "-p", "api_test_parts", "--part", wrong)
        assert run.returncode == 4, wrong  # pytest's status for a wrong command
        assert "expected K/N" in run.stderr
    run = _pytest(suite, "-p", "api_test_parts", "--part-record", str(suite / "r.json"))
    assert run.returncode == 4
    assert not (suite / "r.json").exists()
    # Without --part the helper changes nothing: every test runs.
    run = _pytest(suite, "-p", "api_test_parts")
    assert run.returncode == 0
    assert "20 passed, 1 skipped" in run.stdout
    assert "deselected" not in run.stdout


def test_the_timings_are_written_from_what_the_parts_ran(suite: Path) -> None:
    _run_in_parts(suite, 3)
    out = suite / "timings.json"
    status = parts.main(
        ["timings", "--records", str(suite / "records"), "--measured", "here", "--out", str(out)]
    )
    assert status == 0
    written = json.loads(out.read_text())
    assert written["measured"] == "here"
    assert {file: entry["tests"] for file, entry in written["files"].items()} == {
        "tests/test_a.py": 3, "tests/test_b.py": 1, "tests/test_c.py": 6,
        "tests/test_d.py": 2, "tests/test_e.py": 4, "tests/test_f.py": 5,
    }  # fmt: skip
    assert parts.read_timings(out) == written["files"]


# -- the workflow ----------------------------------------------------------------


def _jobs() -> dict[str, Any]:
    jobs: dict[str, Any] = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    return jobs


def _step(job: dict[str, Any], name_starts: str) -> dict[str, Any]:
    (step,) = [s for s in job["steps"] if s.get("name", "").startswith(name_starts)]
    return dict(step)


def test_each_part_has_the_services_settings_and_limit_the_one_job_had() -> None:
    jobs = _jobs()
    api, tests = jobs["api"], jobs["api-tests"]
    assert tests["services"] == api["services"]
    assert set(tests["services"]) == {"postgres", "minio"}
    assert tests["env"] == api["env"]
    assert tests["env"]["MARKX_TEST_MINIO_REQUIRED"] == "1"
    assert tests["env"]["MARKX_TEST_BACKUP_REQUIRED"] == "1"
    assert tests["runs-on"] == api["runs-on"]
    assert tests["defaults"] == api["defaults"]
    # Prepared the same way: the code, Python, the packages, the roles, the MinIO users.
    assert tests["steps"][:5] == api["steps"][:5]
    assert tests["timeout-minutes"] == api["timeout-minutes"] == 30
    assert tests["needs"] == api["needs"] == "changes"
    assert tests["if"] == api["if"] == "needs.changes.outputs.code == 'true'"


def test_the_parts_are_numbered_from_one_and_a_failed_part_stops_no_other() -> None:
    strategy = _jobs()["api-tests"]["strategy"]
    numbers = strategy["matrix"]["part"]
    assert numbers == list(range(1, len(numbers) + 1))
    assert len(numbers) >= 2
    assert strategy["fail-fast"] is False
    assert set(strategy) == {"fail-fast", "matrix"}
    assert set(strategy["matrix"]) == {"part"}


def test_there_are_twelve_parts_and_the_guard_misses_each_of_them() -> None:
    """D-214: two of eight had come to more than 15 minutes, half of the limit, as one of seven had with
    D-196, six with D-185, five with D-177 and four with D-155."""
    assert _jobs()["api-tests"]["strategy"]["matrix"]["part"] == list(range(1, 13))
    tests, records = _a_good_run(12)
    failures, report, _ = parts.check(tests, records)
    assert failures == []
    assert report[-1].startswith("all 12 parts together: ")
    for part in range(1, 13):
        failures, _, _ = parts.check(tests, [one for one in records if one["part"] != part])
        assert f"part {part} of 12 did not run to its end: it left no record" in failures


def test_each_part_runs_the_command_the_one_job_ran_and_leaves_nothing_out() -> None:
    step = _step(_jobs()["api-tests"], "Tests (")
    assert step["run"] == (
        "uv run pytest -q -p no:cacheprovider "
        "-p api_test_parts --part ${{ matrix.part }}/${{ strategy.job-total }} "
        '--part-record "$RUNNER_TEMP/api-tests-part-${{ matrix.part }}.json"'
    )
    assert "if" not in step
    assert "continue-on-error" not in step
    # The tests run in the parts and nowhere else.
    text = CI.read_text(encoding="utf-8")
    assert text.count("uv run pytest -q") == 1
    assert text.count("uv run pytest") == 2  # and once more, only to list them


def test_the_guard_asks_pytest_itself_and_runs_even_after_a_part_failed() -> None:
    guard = _jobs()["api-tests-guard"]
    assert guard["needs"] == ["changes", "api-tests"]
    assert guard["if"] == "${{ always() && needs.changes.outputs.code == 'true' }}"
    listed = _step(guard, "The full list of tests")
    assert listed["run"] == (
        'uv run pytest --collect-only -q -p no:cacheprovider > "$RUNNER_TEMP/api-tests-full-list.txt"'
    )
    assert "api_test_parts" not in listed["run"]  # pytest's own list, not the helper's
    assert "PYTHONPATH" not in guard.get("env", {})
    assert "PYTHONPATH" not in listed.get("env", {})
    check = _step(guard, "Every test ran exactly once")
    assert " check --full-list " in check["run"]
    assert "--limit-minutes 30" in check["run"]
    assert "continue-on-error" not in check


RESULTS = {
    "CODE": "true", "CHANGES": "success", "SECURITY": "success", "API": "success",
    "API_TESTS": "success", "API_TESTS_GUARD": "success", "WEB": "success",
    "CONTAINERS": "success", "REHEARSAL": "success", "REHEARSAL_GUARD": "success",
    "PLAY": "success",
}  # fmt: skip
DOCUMENTS_ONLY = dict.fromkeys(RESULTS, "skipped") | {
    "CODE": "false", "CHANGES": "success", "SECURITY": "success",
}  # fmt: skip


def _ci_result(results: dict[str, str]) -> int:
    """The last job's own script from ci.yml, run with these results."""
    result = _jobs()["result"]
    assert result["if"] == "always()"
    assert {"changes", "api", "api-tests", "api-tests-guard", "play"} <= set(result["needs"])
    (step,) = result["steps"]
    for name, value in step["env"].items():
        assert name in RESULTS, name
        expected = "outputs.code" if name == "CODE" else ".result"
        assert expected in value, name
    assert step["env"]["API_TESTS"] == "${{ needs.api-tests.result }}"
    assert step["env"]["API_TESTS_GUARD"] == "${{ needs.api-tests-guard.result }}"
    env = {"PATH": os.environ["PATH"], **results}
    return subprocess.run(["bash", "-e", "-c", step["run"]], env=env, check=False).returncode


def test_ci_result_passes_when_every_job_passed_and_for_documents_only() -> None:
    assert _ci_result(RESULTS) == 0
    assert _ci_result(DOCUMENTS_ONLY) == 0


@pytest.mark.parametrize(
    "job", ["API_TESTS", "API_TESTS_GUARD", "API", "PLAY", "REHEARSAL", "REHEARSAL_GUARD"]
)
@pytest.mark.parametrize("ended", ["failure", "cancelled", "skipped", ""])
def test_ci_result_fails_when_a_part_failed_was_stopped_or_was_skipped(
    job: str, ended: str
) -> None:
    """GitHub gives the parts one result together: `failure` when any part
    failed, `cancelled` when any was stopped (the time limit too), `skipped`
    when none ran."""
    assert _ci_result(RESULTS | {job: ended}) == 1


@pytest.mark.parametrize("job", ["API_TESTS", "API_TESTS_GUARD"])
@pytest.mark.parametrize("ended", ["failure", "cancelled"])
def test_ci_result_fails_for_documents_too_if_a_part_ran_and_did_not_pass(
    job: str, ended: str
) -> None:
    assert _ci_result(DOCUMENTS_ONLY | {job: ended}) == 1
