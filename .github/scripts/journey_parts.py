"""Every browser journey ran exactly as often as it should, in one of the parts (D-178).

The journeys (`apps/web/e2e/*.mjs`) and the page weight ran one after another in one job, and that
had grown to 39 minutes of its 60. Now they run in parts at the same time, each with a database, an
API and a website of its own. Which journey runs where stands in `.github/workflows/journeys.yml`
and nowhere else: each is a step there, and the step's line `if: matrix.part == N` is its place.

This is the guard that runs after the parts:

    python3 .github/scripts/journey_parts.py --journeys apps/web/e2e --ran FOLDER

It reads the folder of the journeys itself, and what each part wrote down while it ran
(`journey_notes.sh` beside this file, one file `part-N.txt` each). It fails when a journey of the
folder ran nowhere or more often than it should, when something ran that it does not know, when a
journey did not come to a good end, and when a part did not run or did not come to its end. Every
script of the folder is a journey unless it is named here, so a new one makes the guard fail until
somebody has given it a place; the guard then says where to write it.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

WORKFLOW = ".github/workflows/journeys.yml"
HOW = (
    f'Where to write it: in {WORKFLOW}, job "journeys". Each journey is one step there, with the '
    "command `node e2e/NAME.mjs` and the line `if: matrix.part == N`, N being the part it runs in. "
    "The three sentences at the top of that file say how to choose N. (What several journeys share "
    "is no journey: it is named under TOOLS in .github/scripts/journey_parts.py.)"
)

# What several journeys share, and nobody runs by itself.
TOOLS = frozenset(
    {"a11y.mjs", "google-page.mjs", "mail.mjs", "name.mjs", "phone.mjs", "place.mjs",
     "staff-code.mjs", "telegram-app.mjs", "telegram-code.mjs"}
)
# What `node` runs. Anything else in the folder is no script.
SCRIPTS = frozenset({".mjs", ".js", ".cjs", ".ts", ".mts", ".cts"})
# Runs in the jobs of WebKit, Firefox and the small, slow phone ("main-journeys"), not in a part.
BESIDE = frozenset({"main-journeys.mjs"})
# Runs once for each of these words; every other journey runs once.
WORDS = {"telegram-connection.mjs": ("off", "on")}
# A part that needs longer than this from its beginning gets a warning, not a failure.
LONG_MINUTES = 20


@dataclass
class Run:
    """One time that a part ran a journey."""

    part: int
    journey: str  # its file, and the word it was given when it has several (WORDS)
    began: int
    ended: int | None = None  # None: it began, and its end was never written down
    end: int | None = None

    @property
    def words(self) -> str:
        if self.end is None:
            return "began and did not end"
        return "passed" if self.end == 0 else f"FAILED (exit {self.end})"


@dataclass
class Part:
    number: int
    of: int
    began: int
    runs: list[Run] = field(default_factory=list)
    whole: bool = False  # it came to its end: every step of it passed

    @property
    def minutes(self) -> float:
        """From the part's first step to the end of its last journey."""
        times = [run.ended or run.began for run in self.runs]
        return (max(times) - self.began) / 60 if times else 0.0


def named(command: str) -> str:
    """`e2e/telegram-connection.mjs off /tmp/shots` is "telegram-connection.mjs off"."""
    file, *words = command.split()
    name = file.rsplit("e2e/", 1)[-1]
    return f"{name} {words[0]}" if name in WORDS and words else name


def wanted(folder: Path) -> list[str]:
    """Every run there must be: the journeys of the folder, each as often as it runs."""
    scripts = (path for path in folder.rglob("*") if path.suffix in SCRIPTS)
    files = sorted(path.relative_to(folder).as_posix() for path in scripts)
    journeys = [file for file in files if file not in TOOLS | BESIDE]
    return [f"{file} {word}".rstrip() for file in journeys for word in WORDS.get(file, ("",))]


def read(text: str) -> Part:
    """What one part wrote down; anything that does not add up is refused, not guessed at."""
    first, *lines = text.splitlines()
    match = re.fullmatch(r"part\t([1-9]\d*)\t([1-9]\d*)\t(\d+)", first)
    if match is None:
        raise ValueError(f"does not begin with which part it is: {first!r}")
    part = Part(int(match[1]), int(match[2]), int(match[3]))
    for line in lines:
        if re.fullmatch(r"whole\t\d+", line):
            part.whole = True
            continue
        what, when, end, command = line.split("\t", 3)
        journey = named(command)
        if what == "start":
            part.runs.append(Run(part.number, journey, int(when)))
            continue
        run = part.runs[-1] if part.runs else None
        if what != "end" or run is None or run.journey != journey or run.end is not None:
            raise ValueError(f"an end without its beginning: {line!r}")
        run.ended, run.end = int(when), int(end)
    return part


def check(runs_wanted: list[str], parts: list[Part]) -> tuple[list[str], list[str], list[str]]:
    """Compare the journeys there are with what the parts have really run.
    Returns (failures, the report's lines, warnings)."""
    failures: list[str] = []
    report: list[str] = []
    warnings: list[str] = []
    sizes = sorted({part.of for part in parts})
    if not sizes:
        return ["no part wrote down what it ran: the journeys did not run"], report, warnings
    if len(sizes) > 1:
        failures.append(f"the parts do not agree how many parts there are: {sizes}")
    numbers = Counter(part.number for part in parts)
    for number in range(1, sizes[-1] + 1):
        if not numbers[number]:
            failures.append(f"part {number} of {sizes[-1]} did not run: it wrote nothing down")
    for number, times in sorted(numbers.items()):
        if times > 1 or number > sizes[-1]:
            failures.append(f"part {number} is there {times} times, of {sizes[-1]} parts in all")

    parts = sorted(parts, key=lambda part: part.number)
    runs = [run for part in parts for run in part.runs]
    for part in parts:
        ends = Counter(run.words for run in part.runs)
        said = ", ".join(f"{times} {words}" for words, times in ends.items()) or "none"
        report.append(
            f"part {part.number}: {len(part.runs)} runs ({said}), {part.minutes:.1f} minutes "
            "from its first step to the end of its last journey"
        )
        if part.minutes > LONG_MINUTES:
            warnings.append(
                f"part {part.number} needed {part.minutes:.1f} minutes, more than {LONG_MINUTES}: "
                f"move a journey to another part, or add a part ({WORKFLOW})"
            )
    failures += [f"{run.journey} {run.words}, in part {run.part}" for run in runs if run.end != 0]
    stopped = [str(part.number) for part in parts if not part.whole]
    failures += [
        f"part {number} did not come to its end: a step failed or was stopped" for number in stopped
    ]
    all_whole = not stopped and len(parts) == sizes[-1]

    lost = False
    where: dict[str, list[int]] = {}
    for run in runs:
        where.setdefault(run.journey, []).append(run.part)
    for journey in runs_wanted:
        if journey not in where:
            lost = True
            failures.append(f"{journey} ran in no part")
    for journey, places in sorted(where.items()):
        in_parts = "part " + " and part ".join(str(number) for number in places)
        if journey not in runs_wanted:
            lost = True
            failures.append(f"{journey} ran in {in_parts}, and is no journey that a part runs")
        elif len(places) > 1:
            lost = True
            failures.append(f"{journey} ran {len(places)} times, in {in_parts}, not once")
    if lost and all_whole:
        failures.append(HOW)
    elif lost:
        failures.append(
            "(What ran in no part may have its place all the same, after the step that failed: "
            "repair that one first.)"
        )
    if all_whole:
        least = min(parts, key=lambda part: part.minutes)
        report.append(f"part {least.number} has the least to do: a new journey has most room there")
    report.append(f"{len(runs)} runs in all; the folder asks for {len(runs_wanted)}")
    return failures, report, warnings


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Every browser journey ran, once (D-178).")
    parser.add_argument("--journeys", type=Path, required=True, help="the folder apps/web/e2e")
    parser.add_argument("--ran", type=Path, required=True, help="what the parts wrote down")
    options = parser.parse_args(arguments)

    parts, failures = [], []
    for path in sorted(options.ran.rglob("part-*.txt")):
        try:
            parts.append(read(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            failures.append(f"what {path.name} says cannot be read: {exc}")
    runs_wanted = wanted(options.journeys)
    if not runs_wanted:
        failures.append(f"there is no journey in {options.journeys}")
    found, report, warnings = check(runs_wanted, parts)
    failures += found
    for part in sorted(parts, key=lambda part: part.number):
        for run in part.runs:
            seconds = "" if run.ended is None else f", {run.ended - run.began} s"
            sys.stdout.write(f"part {part.number}  {run.journey}: {run.words}{seconds}\n")
    sys.stdout.write("\n" + "".join(f"{line}\n" for line in report))
    for warning in warnings:
        # GitHub shows a line of this form as a warning on the run's page.
        sys.stdout.write(f"::warning title=Browser journeys::{warning}\n")
    if failures:
        sys.stdout.write("\nThe browser journeys did NOT each run as often as they should:\n")
        sys.stdout.write("".join(f"  {failure}\n" for failure in failures))
        return 1
    sys.stdout.write("\nEvery journey ran as often as it should, and passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
