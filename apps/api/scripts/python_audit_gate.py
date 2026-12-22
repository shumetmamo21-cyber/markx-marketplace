"""The Python dependency audit for CI (D-084; with reviewed exceptions, D-122).

    uv run python -m scripts.python_audit_gate

It runs pip-audit over everything installed, development tools included, and
fails on every known weakness, whatever its seriousness, exactly as
`uv run pip-audit` alone does. The one difference: a weakness that is written
down in `.github/security/pip-audit-allowlist.json` passes, and only while
all of this is true:

* the entry names the weakness, the package and the exact version;
* its review has not expired;
* no repaired version exists. As soon as pip-audit names one, the entry
  counts for nothing and the check fails until the package is upgraded.

So nothing is allowed for ever, and nothing is allowed by accident. An answer
of pip-audit that cannot be read, or a package it could not look up, fails.

Exit status 0 when nothing unreviewed was found, 1 otherwise.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

ALLOWLIST = Path(__file__).parents[3] / ".github" / "security" / "pip-audit-allowlist.json"
NEEDED = ("id", "package", "version", "reviewed", "expires", "reason")


def judge(
    report: dict[str, Any], allowed: list[dict[str, str]], today: date
) -> tuple[list[str], list[str]]:
    """Return (failures, notes) for one answer of pip-audit."""
    failures: list[str] = []
    notes: list[str] = []
    entries = {(entry["package"], entry["version"], entry["id"]): entry for entry in allowed}
    seen: set[tuple[str, str, str]] = set()

    dependencies = report["dependencies"]
    if not dependencies:
        failures.append("pip-audit looked at no package at all")
    for package in dependencies:
        name = package["name"]
        if "skip_reason" in package:
            failures.append(f"{name} was not looked up: {package['skip_reason']}")
            continue
        version = package["version"]
        for weakness in package["vulns"]:
            names = [weakness["id"], *weakness.get("aliases", [])]
            what = f"{name} {version}: {', '.join(names)}"
            repaired = weakness.get("fix_versions") or []
            key = next(((name, version, n) for n in names if (name, version, n) in entries), None)
            if key is None:
                failures.append(f"not reviewed: {what}{_repaired(repaired)}")
                continue
            seen.add(key)
            entry = entries[key]
            if repaired:
                failures.append(f"upgrade it now: {what}{_repaired(repaired)}")
            elif date.fromisoformat(entry["expires"]) < today:
                failures.append(f"its review expired on {entry['expires']}: {what}")
            else:
                notes.append(f"allowed until {entry['expires']}: {what}. {entry['reason']}")
    for key in sorted(entries.keys() - seen):
        notes.append(f"{key[2]} ({key[0]} {key[1]}) is allowed but no longer found; remove it")
    return failures, notes


def _repaired(versions: list[str]) -> str:
    return f" (repaired in {', '.join(versions)})" if versions else " (no repaired version yet)"


def read_allowlist(text: str) -> list[dict[str, str]]:
    """The entries; one that leaves anything out is refused, not guessed at."""
    entries: list[dict[str, str]] = json.loads(text)["weaknesses"]
    for entry in entries:
        missing = [field for field in NEEDED if not entry.get(field)]
        if missing:
            raise ValueError(f"an entry of {ALLOWLIST.name} has no {', '.join(missing)}")
        date.fromisoformat(entry["expires"])
    return entries


def main() -> int:
    allowed = read_allowlist(ALLOWLIST.read_text(encoding="utf-8"))
    answer = subprocess.run(
        [sys.executable, "-m", "pip_audit", "--progress-spinner", "off", "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    sys.stderr.write(answer.stderr)
    # pip-audit answers 0 when it found nothing and 1 when it found something
    # or could not do its work: only an answer that can be read tells which.
    try:
        report = json.loads(answer.stdout)
        failures, notes = judge(report, allowed, datetime.now(UTC).date())
    except (ValueError, KeyError, TypeError) as exc:
        sys.stderr.write(f"pip-audit gave no answer that can be read ({exc!r}).\n")
        return 1
    found = sum(len(package.get("vulns", [])) for package in report["dependencies"])
    if answer.returncode not in (0, 1) or (answer.returncode == 1 and not found):
        failures.append(f"pip-audit ended with status {answer.returncode}")
    for note in notes:
        sys.stdout.write(f"note: {note}\n")
    if failures:
        sys.stdout.write("The Python dependency audit failed:\n")
        for failure in failures:
            sys.stdout.write(f"  {failure}\n")
        return 1
    sys.stdout.write(f"{len(report['dependencies'])} packages: no unreviewed weakness.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
