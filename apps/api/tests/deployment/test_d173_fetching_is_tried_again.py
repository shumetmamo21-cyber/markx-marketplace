"""D-173: what GitHub's checks fetch from somebody else's server is asked for again when that server
does not answer; and nothing else is ever tried again."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[4]
SCRIPT = ROOT / ".github/scripts/try_again.sh"


def _run(*command: str) -> int:
    return subprocess.run(
        [str(SCRIPT), *command], env={"PATH": "/usr/bin:/bin", "TRY_AGAIN_SECONDS": "0"},
        capture_output=True, check=False,
    ).returncode  # fmt: skip


def test_it_is_asked_again_and_not_for_ever(tmp_path: Path) -> None:
    asked = tmp_path / "asked"
    says_yes_at = 'echo x >> "$1"; [ "$(wc -l < "$1")" -ge "$2" ]'
    assert _run("bash", "-c", says_yes_at, "_", str(asked), "3") == 0
    assert len(asked.read_text().split()) == 3
    assert _run("bash", "-c", says_yes_at, "_", str(asked), "99") == 1
    assert len(asked.read_text().split()) == 3 + 5


def test_only_images_are_fetched_with_it() -> None:
    uses = [
        line.strip()
        for path in (*ROOT.glob(".github/workflows/*.yml"), *ROOT.glob("infra/production/**/*.sh"))
        for line in path.read_text().replace("\\\n", " ").splitlines()
        if "try_again.sh" in line
    ]
    # With the registry of the rehearsal (D-194) and the walk under another name (D-196).
    assert len(uses) == 5
    assert all(" pull --quiet " in one for one in uses), uses
