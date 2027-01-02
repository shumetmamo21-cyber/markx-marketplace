"""The guard of the production rehearsal in pieces (D-214).

One after another the checks of `infra/production/rehearsal/rehearse.sh` took 34 of the 40 minutes
that the job may take. CI runs them in pieces at the same time, each on a machine of its own with a
stack of its own (`rehearse.sh --piece server|launch|gone`). This program reads the script itself for
everything that it checks, and compares that with what the pieces wrote down while they ran:

    python .github/scripts/rehearsal_pieces.py --script infra/production/rehearsal/rehearse.sh --ran DIR

It fails when a piece did not run or did not come to its end, when a section of the script began in
no piece, when a check of the script was reached by no piece, and when one failed. So a new section
without a piece makes it fail, and nobody keeps a list.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# More than this of the 40 minutes, and the guard warns: two thirds.
LONG_MINUTES = 26
SAYS_A_CHECK = re.compile(r'(?<![\w$-])(?:pass|check|refuse) +"')

# One check in two sentences, for two kinds of machine: either of them is that check.
EITHER = (
    (r"TLS 1\.1 is refused by the server", r"TLS 1\.1 is refused \(the local OpenSSL .*"),
    (
        r"the renewal timer's units .* and systemd accepts them",
        r"the renewal timer's units .*weaker evidence\)",
    ),
)


@dataclass
class Piece:
    name: str
    sections: list[str] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    minutes: float = 0.0
    whole: bool = False


def _words_from(text: str, start: int) -> str:
    """The words in double quotes that begin at `start`, as a pattern: what the shell fills in may be anything."""
    pattern, at = "", start
    while text[at] != '"':
        if text[at] == "\\":
            pattern += re.escape(text[at + 1])
            at += 2
        elif text[at] != "$":
            pattern += re.escape(text[at])
            at += 1
        elif text[at + 1] in "({":
            opens, closes = ("(", ")") if text[at + 1] == "(" else ("{", "}")
            depth, at = 1, at + 2
            while depth:
                depth += (text[at] == opens) - (text[at] == closes)
                at += 1
            pattern += ".*"
        else:
            name = re.match(r"\$(\w+|[!?*@#$-])", text[at:])
            if name is None:
                raise ValueError(f"words that this guard cannot read: {text[start : start + 80]!r}")
            pattern += ".*"
            at += len(name[0])
    return pattern


def asked_for(script: str) -> tuple[list[str], list[str], list[str]]:
    """The pieces, the sections and the checks (as patterns) that the script has."""
    names = re.search(r"^pieces=\(([a-z ]+)\)$", script, re.MULTILINE)
    if names is None:
        raise ValueError("the script does not say which pieces it has (pieces=(…))")
    sections = re.findall(r'^\s*section "(.+)"$', script, re.MULTILINE)
    checks = []
    for line in script.splitlines(keepends=True):
        if line.lstrip().startswith("#"):
            continue
        # A piece of a program that stands in the script has no such words; what a line says twice
        # (one way or another) is two checks, and each has to be reached.
        for found in SAYS_A_CHECK.finditer(line):
            checks.append(_words_from(line, found.end()))
    return names[1].split(), sections, [one for one in checks if one != ".*"]


def read(text: str) -> Piece:
    """What one piece wrote down; what does not add up is refused, not guessed at."""
    first, *lines = text.splitlines()
    kind, _, name = first.partition("\t")
    if kind != "piece" or not name:
        raise ValueError(f"does not begin with which piece it is: {first!r}")
    piece = Piece(name)
    for line in lines:
        kind, _, words = line.partition("\t")
        if kind == "section":
            piece.sections.append(words)
        elif kind == "PASS":
            piece.passed.append(words)
        elif kind == "FAIL":
            piece.failed.append(words)
        elif kind == "whole":
            passed, failed, seconds = (int(one) for one in words.split("\t"))
            if (passed, failed) != (len(piece.passed), len(piece.failed)):
                raise ValueError(f"{name} counted {passed} and {failed}, and wrote down others")
            piece.whole, piece.minutes = True, seconds / 60
        else:
            raise ValueError(f"a line that means nothing: {line!r}")
    return piece


def check(script: str, pieces: list[Piece]) -> tuple[list[str], list[str], list[str]]:
    """Returns (failures, the report's lines, warnings)."""
    names, sections, checks = asked_for(script)
    failures: list[str] = []
    report: list[str] = []
    warnings: list[str] = []
    there = [piece.name for piece in pieces]
    for name in names:
        if there.count(name) != 1:
            failures.append(f"the piece {name!r} is there {there.count(name)} times, not once")
    failures += [
        f"a piece that the script does not have: {name}" for name in there if name not in names
    ]
    for piece in pieces:
        report.append(
            f"{piece.name}: {len(piece.passed)} passed, {len(piece.failed)} failed, in "
            f"{len(piece.sections)} sections and {piece.minutes:.1f} minutes"
        )
        if not piece.whole:
            failures.append(f"{piece.name} did not come to its end")
        failures += [f"{piece.name}: {words}" for words in piece.failed]
        if piece.minutes > LONG_MINUTES:
            warnings.append(
                f"{piece.name} needed {piece.minutes:.1f} minutes, more than {LONG_MINUTES}"
            )
    began = {words for piece in pieces for words in piece.sections}
    failures += [
        f"this section ran in no piece: {words}" for words in sections if words not in began
    ]
    failures += [
        f"this section ran and the script has it not: {words}"
        for words in sorted(began - set(sections))
    ]
    # A check that failed was reached: what it says then is often another sentence, and is named above.
    said = [words for piece in pieces for words in piece.passed]
    for pair in EITHER:
        if any(re.fullmatch(one, words) for one in pair for words in said):
            said += [
                _readable(one)
                for one in checks
                if any(re.fullmatch(x, _readable(one)) for x in pair)
            ]
    never = [one for one in checks if not any(re.fullmatch(one, words) for words in said)]
    if not any(piece.failed for piece in pieces):
        failures += [f"no piece came to this check: {_readable(one)}" for one in never]
    report.append(
        f"all pieces together: {sum(len(piece.passed) for piece in pieces)} passed; the script has "
        f"{len(sections)} sections and {len(checks)} places that check something"
    )
    return failures, report, warnings


def _readable(pattern: str) -> str:
    return re.sub(r"\\(.)", r"\1", pattern.replace(".*", "…"))


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Every check of the rehearsal ran (D-214).")
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--ran", type=Path, required=True, help="what the pieces wrote down")
    options = parser.parse_args(arguments)
    pieces, unread = [], []
    for path in sorted(options.ran.rglob("rehearsal-*.txt")):
        try:
            pieces.append(read(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            unread.append(f"what {path.name} says cannot be read: {exc}")
    failures, report, warnings = check(options.script.read_text(encoding="utf-8"), pieces)
    sys.stdout.write("".join(f"{line}\n" for line in report))
    for warning in warnings:
        sys.stdout.write(f"::warning title=Production rehearsal::{warning}\n")
    if unread or failures:
        sys.stdout.write("\nThe rehearsal did NOT run as a whole:\n")
        sys.stdout.write("".join(f"  {failure}\n" for failure in [*unread, *failures]))
        return 1
    sys.stdout.write("\nEvery check of the rehearsal ran, and passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
