"""`install` for the tests of deploy.sh (D-198): whoever runs them need not be the machine's administrator,
who alone may give a file away. Everything else of it happens."""

from __future__ import annotations

from pathlib import Path

PROGRAM = """#!/usr/bin/env bash
[[ $(/usr/bin/id -u) != 0 ]] || exec /usr/bin/install "$@"
words=()
while (( $# )); do case "$1" in -o|-g) shift 2 ;; *) words+=("$1"); shift ;; esac; done
exec /usr/bin/install "${words[@]}"
"""


def gives_no_file_away(bin_dir: Path) -> None:
    (bin_dir / "install").write_text(PROGRAM)
    (bin_dir / "install").chmod(0o755)
