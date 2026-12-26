"""The stand-in of the visit to Google Cloud (D-152) starts whatever else runs beside it."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.standins import google_visit


def test_its_programs_are_never_open_for_writing_in_the_tests_own_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else a child that another thread starts at that moment has them open too, and Linux
    refuses to start them. On the code before this the program was written here."""
    program = tmp_path / "bin/gcloud"
    opened: list[str] = []
    before = Path.open

    def noted(self: Path, mode: str = "r", *rest: object, **more: object) -> object:
        if "w" in mode or "a" in mode:
            opened.append(self.name)
        return before(self, mode, *rest, **more)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", noted)
    google_visit.executable(program, "#!/bin/sh\necho here\n")
    assert opened == []
    done = subprocess.run([str(program)], capture_output=True, text=True, check=True)
    assert done.stdout == "here\n"
