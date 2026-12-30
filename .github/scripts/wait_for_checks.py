"""Waits until every check that a push to main started for one commit has ended (D-194).

    python3 .github/scripts/wait_for_checks.py REPOSITORY COMMIT OWN_RUN_ID

Prints `passed=true` when each of them passed, `passed=false` otherwise, for $GITHUB_OUTPUT; what it
sees meanwhile goes to the log. It only reads (GITHUB_TOKEN with `actions: read`). What GitHub starts by
the clock, as the look from outside at the live site, says nothing about the commit and is not waited for.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from http.client import HTTPException
from typing import Any

# The run that every push to main starts. Without it nothing is known.
ALWAYS = "CI"
# GitHub starts all runs of a push within moments; after so long the list of them is whole.
FIRST_LOOK = 120
BETWEEN = 60
AT_MOST = 2 * 60 * 60

Run = dict[str, Any]


def verdict(runs: list[Run], own: int) -> bool | None:
    """None while something is not over. Of a run that was started again the newest try counts, which is
    how GitHub itself lists it."""
    others = [run for run in runs if run["event"] == "push" and run["id"] != own]
    if any(run["status"] == "completed" and run["conclusion"] != "success" for run in others):
        return False
    if not any(run["name"] == ALWAYS for run in others):
        return None
    return True if all(run["status"] == "completed" for run in others) else None


def wait(
    look: Callable[[], list[Run]],
    own: int,
    *,
    sleep: Callable[[float], None] = time.sleep,
    say: Callable[[str], None] = lambda line: print(line, file=sys.stderr, flush=True),
) -> bool:
    waited = FIRST_LOOK
    sleep(FIRST_LOOK)
    while True:
        try:
            runs = look()
        except (OSError, HTTPException, ValueError, KeyError) as exc:
            # GitHub did not answer: asked again, and never taken for a yes.
            say(f"{waited // 60} min: no answer ({type(exc).__name__})")
        else:
            seen = [f"{run['name']}: {run['conclusion'] or run['status']}"
                    for run in runs if run["event"] == "push" and run["id"] != own]  # fmt: skip
            say(f"{waited // 60} min: {', '.join(seen) or 'nothing yet'}")
            found = verdict(runs, own)
            if found is not None:
                return found
        if waited >= AT_MOST:
            say("not over in time")
            return False
        sleep(BETWEEN)
        waited += BETWEEN


def runs_of(repository: str, commit: str) -> list[Run]:
    request = urllib.request.Request(  # noqa: S310 (GitHub's own address)
        f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{repository}"
        f"/actions/runs?head_sha={commit}&event=push&per_page=100",
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                 "Accept": "application/vnd.github+json"},
    )  # fmt: skip
    with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310
        return list(json.load(answer)["workflow_runs"])


def main() -> int:
    repository, commit, own = sys.argv[1:]
    passed = wait(lambda: runs_of(repository, commit), int(own))
    print(f"passed={'true' if passed else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
