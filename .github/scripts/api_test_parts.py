"""The API tests in parts that run at the same time (D-125).

GitHub stops a job after its time limit, 30 minutes, and the API tests, run
one after another in one job, had grown to that: on 22 December 2026 CI run
233 was stopped twice, at 92% and at 87%, and no test had failed. CI now runs
them in several jobs at the same time, each with its own PostgreSQL and MinIO.
This file does the two things that make that safe.

1. As a pytest plugin it gives a job its share of the test FILES, and writes
   down what the job really ran (from `apps/api`):

       PYTHONPATH=../../.github/scripts uv run pytest -q -p no:cacheprovider \\
           -p api_test_parts --part 2/4 --part-record part-2.json

   Nobody keeps a list of which file runs where. Every job collects every
   test, as pytest always does, and one rule (`split`) deals the files out:
   the longest file first, each to the part that has the least to do so far.
   How long a file takes is read from `api-test-timings.json` beside this
   file, measured on GitHub; a file that is not in it yet (a new one) counts
   as an average test for each of its tests. So a new test file joins a part
   by itself, and the timings only decide how even the parts are, never
   whether a test runs.

2. As a command it is the guard that runs after the parts:

       uv run python ../../.github/scripts/api_test_parts.py check \\
           --full-list full.txt --records DIR

   `full.txt` is what `uv run pytest --collect-only -q -p no:cacheprovider`
   prints WITHOUT this plugin: pytest's own list of every test. The guard
   fails unless every part left its record, every part was given that same
   list, every part ran exactly its share, and every test of the list ran
   exactly once, in exactly one part. A test that failed did run: the part's
   own job reports the failure, and "CI result" with it.

   The same command with `timings` instead of `check` writes
   `api-test-timings.json` again from the records of a run:

       uv run python ../../.github/scripts/api_test_parts.py timings \\
           --records DIR --measured "CI run 240, 3 January 2027"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
TIMINGS = HERE / "api-test-timings.json"
# pytest's own outcomes: what it counts in the last line of a run.
OUTCOMES = ("passed", "skipped", "failed", "error", "xfailed", "xpassed")


def file_of(test: str) -> str:
    """`tests/api/test_cart.py::test_a[1]` is in `tests/api/test_cart.py`."""
    return test.split("::", 1)[0]


# -- the rule that deals the files out ----------------------------------------


def split(tests: list[str], timings: dict[str, dict[str, float]], parts: int) -> dict[str, int]:
    """Which part runs each test file: {file: part}, the parts counted from 1.

    Every job works this out alone and must reach the same answer, so the
    answer depends on nothing but the tests, the timings and the number of
    parts: not on the order of the tests, the machine or the time.
    """
    count = Counter(file_of(test) for test in tests)
    known = {
        file: timings[file]
        for file in count
        if file in timings and timings[file]["tests"] > 0 and timings[file]["seconds"] >= 0
    }
    measured_tests = sum(entry["tests"] for entry in known.values())
    # A file nobody has measured: each of its tests counts as an average one.
    average = sum(entry["seconds"] for entry in known.values()) / measured_tests if known else 1.0

    def seconds(file: str) -> float:
        if file in known:  # tests added to a file since it was measured count too
            return known[file]["seconds"] * count[file] / known[file]["tests"]
        return average * count[file]

    work = [0.0] * parts
    part_of: dict[str, int] = {}
    for file in sorted(count, key=lambda file: (-seconds(file), file)):
        least = min(range(parts), key=lambda part: (work[part], part))
        part_of[file] = least + 1
        work[least] += seconds(file)
    return part_of


def read_timings(path: Path = TIMINGS) -> dict[str, dict[str, float]]:
    """{file: {"tests": how many, "seconds": how long}}; nothing if never measured."""
    if not path.exists():
        return {}
    files: dict[str, dict[str, float]] = json.loads(path.read_text(encoding="utf-8"))["files"]
    return files


# -- the pytest plugin ---------------------------------------------------------


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("markx-parts", "MarkX: the tests in parts (D-125)")
    group.addoption("--part", metavar="K/N", help="run part K of N of the test files")
    group.addoption("--part-record", metavar="FILE", help="write down what this part ran")


def pytest_configure(config: pytest.Config) -> None:
    _leave_the_environment_as_it_was()
    wanted, record = config.getoption("--part"), config.getoption("--part-record")
    if wanted is None:
        if record is not None:
            raise pytest.UsageError("--part-record needs --part K/N")
        return
    match = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", wanted)
    if match is None or int(match[1]) > int(match[2]):
        raise pytest.UsageError(f"--part {wanted}: expected K/N with 1 <= K <= N, as in 2/4")
    part = _Part(int(match[1]), int(match[2]), Path(record) if record else None)
    config.pluginmanager.register(part, "markx-api-test-part")


def _leave_the_environment_as_it_was() -> None:
    """PYTHONPATH is how pytest finds this file, and nothing else needs it.
    Taken out again here, the tests, and every program a test starts, find the
    environment exactly as it was before the tests ran in parts."""
    kept = [
        entry
        for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep)
        if entry and Path(entry).resolve() != HERE
    ]
    if kept:
        os.environ["PYTHONPATH"] = os.pathsep.join(kept)
    else:
        os.environ.pop("PYTHONPATH", None)


class _Part:
    """One part of the tests: takes its share, and records what really ran."""

    def __init__(self, part: int, of: int, record: Path | None) -> None:
        self.part, self.of, self.record = part, of, record
        self.given: list[str] | None = None  # every test pytest collected here
        self.share: list[str] = []  # the tests of this part's files
        self.ran: list[dict[str, Any]] = []  # one entry each time a test ran
        self.files = (0, 0)
        self.started = time.monotonic()

    # Last, so that the share is taken of what pytest would really run here:
    # after `-k`, `-m` and `--deselect` have taken out whatever they take out.
    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(
        self, config: pytest.Config, items: list[pytest.Item]
    ) -> None:
        self.given = [item.nodeid for item in items]
        part_of = split(self.given, read_timings(), self.of)
        mine = [item for item in items if part_of[file_of(item.nodeid)] == self.part]
        # TRIAL, never merge (D-125, proof 2): a mistake planted on purpose.
        # One test is left out of every part, and no part says so.
        left_out = "tests/unit/test_money.py::test_formats_negative_amounts"
        mine = [item for item in mine if item.nodeid != left_out]
        others = [item for item in items if part_of[file_of(item.nodeid)] != self.part]
        self.share = [item.nodeid for item in mine]
        self.files = (sum(1 for part in part_of.values() if part == self.part), len(part_of))
        if others:
            config.hook.pytest_deselected(items=others)
            items[:] = mine

    def pytest_report_collectionfinish(self) -> str:
        return self._in_words()

    def _in_words(self) -> str:
        return (
            f"part {self.part} of {self.of}: {self.files[0]} of {self.files[1]} test files, "
            f"{len(self.share)} of {len(self.given or [])} tests"
        )

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # pytest reports a test in up to three steps: setup, call, teardown.
        if report.when == "setup" or not self.ran or self.ran[-1]["test"] != report.nodeid:
            self.ran.append({"test": report.nodeid, "outcome": "passed", "seconds": 0.0})
        entry = self.ran[-1]
        entry["seconds"] = round(entry["seconds"] + report.duration, 3)
        expected_to_fail = hasattr(report, "wasxfail")
        if report.failed:
            if entry["outcome"] != "failed":
                entry["outcome"] = "failed" if report.when == "call" else "error"
        elif report.skipped and entry["outcome"] == "passed":
            entry["outcome"] = "xfailed" if expected_to_fail else "skipped"
        elif report.passed and expected_to_fail and report.when == "call":
            entry["outcome"] = "xpassed"

    def pytest_terminal_summary(self, terminalreporter: Any) -> None:
        terminalreporter.write_line(self._in_words())

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, exitstatus: int) -> None:
        if self.record is None:
            return
        record = {
            "part": self.part,
            "of": self.of,
            "exit": int(exitstatus),
            "seconds": round(time.monotonic() - self.started, 1),
            "given": self.given,
            "share": self.share,
            "ran": self.ran,
        }
        self.record.parent.mkdir(parents=True, exist_ok=True)
        unfinished = self.record.with_name(self.record.name + ".unfinished")
        unfinished.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        unfinished.replace(self.record)


# -- the guard -----------------------------------------------------------------


def read_full_list(text: str) -> list[str]:
    """The tests in what `pytest --collect-only -q` printed. pytest ends the
    list with how many tests it collected; anything that does not add up is
    refused, not guessed at."""
    lines = text.splitlines()
    tests = [line for line in lines if "::" in line and " " not in line.split("::", 1)[0]]
    said = [re.fullmatch(r"(\d+) tests? collected in .*", line) for line in lines]
    counts = [int(match[1]) for match in said if match]
    if len(counts) != 1:
        raise ValueError("the full list does not end with pytest's count of the tests collected")
    if counts[0] != len(tests) or not tests:
        raise ValueError(
            f"pytest collected {counts[0]} tests, but the full list names {len(tests)}"
        )
    return tests


def _some(tests: list[str] | set[str], limit: int = 10) -> str:
    names = sorted(tests)
    more = f"\n      ... and {len(names) - limit} more" if len(names) > limit else ""
    return "".join(f"\n      {name}" for name in names[:limit]) + more


def check(
    full: list[str], records: list[dict[str, Any]], limit_minutes: float | None = None
) -> tuple[list[str], list[str], list[str]]:
    """Compare the full list of tests with what the parts really ran.
    Returns (failures, the report's lines, warnings)."""
    failures: list[str] = []
    report: list[str] = []
    warnings: list[str] = []
    wanted = Counter(full)
    twice_listed = [test for test, times in wanted.items() if times > 1]
    if twice_listed:
        failures.append(f"the full list names a test more than once:{_some(twice_listed)}")
    if not records:
        return [*failures, "no part left a record: the tests did not run"], report, warnings

    sizes = sorted({record["of"] for record in records})
    if len(sizes) != 1:
        failures.append(f"the parts do not agree how many parts there are: {sizes}")
    of = sizes[-1]
    by_part: dict[int, dict[str, Any]] = {}
    for record in records:
        if record["part"] in by_part:
            failures.append(f"two records say they are part {record['part']}")
        by_part[record["part"]] = record
    for part in range(1, of + 1):
        if part not in by_part:
            failures.append(f"part {part} of {of} did not run to its end: it left no record")
    for part in sorted(set(by_part) - set(range(1, of + 1))):
        failures.append(f"a record says it is part {part}, and there are only {of} parts")

    ran_in: dict[str, list[int]] = {}
    totals: Counter[str] = Counter()
    skipped: list[str] = []
    for part, record in sorted(by_part.items()):
        name = f"part {part} of {record['of']}"
        ran = Counter(entry["test"] for entry in record["ran"])
        outcomes = Counter(entry["outcome"] for entry in record["ran"])
        totals.update(outcomes)
        skipped += [entry["test"] for entry in record["ran"] if entry["outcome"] == "skipped"]
        for test, times in ran.items():
            ran_in.setdefault(test, []).extend([part] * times)
        counted = ", ".join(f"{outcomes[o]} {o}" for o in OUTCOMES if outcomes[o])
        minutes = record["seconds"] / 60
        report.append(
            f"{name}: {sum(ran.values())} tests ran ({counted or 'none'}) in {minutes:.1f} minutes"
        )
        if limit_minutes is not None and minutes > limit_minutes / 2:
            warnings.append(
                f"{name} needed {minutes:.1f} minutes, more than half of the limit of "
                f"{limit_minutes:g} minutes: measure the timings again, or add a part "
                "(.github/scripts/api_test_parts.py)"
            )
        # 0: every test passed. 1: some test failed. Anything else: pytest
        # did not get through the tests (interrupted, broken, nothing to run).
        if record["exit"] not in (0, 1):
            failures.append(
                f"{name} did not run to its end: pytest ended with status {record['exit']}"
            )
        if record["given"] is None:
            failures.append(f"{name} collected no tests at all")
            continue
        given = Counter(record["given"])
        if given != wanted:
            missing, extra = set(wanted - given), set(given - wanted)
            if missing:
                failures.append(
                    f"{name} was not given {len(missing)} tests of the full list:{_some(missing)}"
                )
            if extra:
                failures.append(
                    f"{name} was given {len(extra)} tests the full list does not have:{_some(extra)}"
                )
        share = Counter(record["share"])
        if ran != share:
            not_run, not_its = set(share - ran), set(ran - share)
            if not_run:
                failures.append(
                    f"{name} did not run {len(not_run)} tests of its share:{_some(not_run)}"
                )
            if not_its:
                failures.append(
                    f"{name} ran {len(not_its)} tests more often than its share says:{_some(not_its)}"
                )

    never = [test for test in wanted if test not in ran_in]
    if never:
        failures.append(f"{len(never)} tests of the full list ran in no part:{_some(never)}")
    for test, where in sorted(ran_in.items()):
        if len(where) > 1:
            parts = " and ".join(f"part {part}" for part in sorted(set(where)))
            failures.append(f"a test ran {len(where)} times, in {parts}: {test}")
    unknown = [test for test in ran_in if test not in wanted]
    if unknown:
        failures.append(
            f"{len(unknown)} tests ran that the full list does not have:{_some(unknown)}"
        )

    counted = ", ".join(f"{totals[o]} {o}" for o in OUTCOMES if totals[o])
    report.append(
        f"all {len(by_part)} parts together: {sum(totals.values())} tests ran ({counted or 'none'}); "
        f"the full list has {len(full)}"
    )
    report += [f"skipped: {test}" for test in sorted(skipped)]
    return failures, report, warnings


def read_records(folder: Path) -> list[dict[str, Any]]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.rglob("*.json"))]


def timings_of(records: list[dict[str, Any]], measured: str) -> dict[str, Any]:
    """What `api-test-timings.json` holds, from the records of one run."""
    files: dict[str, dict[str, float]] = {}
    for record in records:
        for entry in record["ran"]:
            file = files.setdefault(file_of(entry["test"]), {"tests": 0, "seconds": 0.0})
            file["tests"] += 1
            file["seconds"] += entry["seconds"]
    for file in files.values():
        file["seconds"] = round(file["seconds"], 1)
    return {
        "_comment": (
            "How long each file of the API tests took on GitHub, written by "
            "`api_test_parts.py timings` and read by `split` in the same file, only to make "
            "the parts take about the same time (D-125). Nobody needs to edit this: a test "
            "file that is not here still runs, counted as an average test for each of its "
            "tests. Measure again when the guard warns that a part needs more than half of "
            "the time limit."
        ),
        "measured": measured,
        "files": dict(sorted(files.items())),
    }


def timings_as_text(timings: dict[str, Any]) -> str:
    """The file's text: one line for each test file, so a change is easy to read."""
    text = json.dumps({**timings, "files": {}}, indent=2, ensure_ascii=False)
    lines = [
        f"    {json.dumps(file)}: {json.dumps(entry)}" for file, entry in timings["files"].items()
    ]
    files = "{\n" + ",\n".join(lines) + "\n  }"
    return text.replace('"files": {}', '"files": ' + files) + "\n"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The API tests in parts (D-125).")
    commands = parser.add_subparsers(dest="command", required=True)
    guard = commands.add_parser("check", help="every test ran exactly once, in exactly one part")
    guard.add_argument("--full-list", type=Path, required=True)
    guard.add_argument("--records", type=Path, required=True)
    guard.add_argument("--limit-minutes", type=float)
    measure = commands.add_parser(
        "timings", help="write api-test-timings.json from a run's records"
    )
    measure.add_argument("--records", type=Path, required=True)
    measure.add_argument("--measured", required=True, help="where and when, in words")
    measure.add_argument("--out", type=Path, default=TIMINGS)
    options = parser.parse_args(arguments)

    records = read_records(options.records) if options.records.is_dir() else []
    if options.command == "timings":
        if not records:
            sys.stderr.write(f"no records in {options.records}\n")
            return 1
        options.out.write_text(timings_as_text(timings_of(records, options.measured)), "utf-8")
        sys.stdout.write(f"wrote {options.out}\n")
        return 0

    try:
        full = read_full_list(options.full_list.read_text(encoding="utf-8"))
        failures, report, warnings = check(full, records, options.limit_minutes)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.stdout.write(f"The guard could not read what it was given: {exc!r}\n")
        return 1
    for line in report:
        sys.stdout.write(line + "\n")
    for warning in warnings:
        # GitHub shows a line of this form as a warning on the run's page.
        sys.stdout.write(f"::warning title=API tests::{warning}\n")
    if failures:
        sys.stdout.write("\nThe API tests did NOT each run exactly once:\n")
        for failure in failures:
            sys.stdout.write(f"  {failure}\n")
        return 1
    sys.stdout.write("\nEvery test of the full list ran exactly once, in exactly one part.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
