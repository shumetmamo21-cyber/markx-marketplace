"""The Python dependency audit lets nothing pass by accident (D-084, D-122),
and what it was told to let pass cannot reach MarkX."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from scripts import python_audit_gate
from scripts.python_audit_gate import ALLOWLIST, judge, main, read_allowlist

API_ROOT = Path(__file__).parents[2]
CI = API_ROOT.parents[1] / ".github" / "workflows" / "ci.yml"

ENTRY = {
    "id": "CVE-2026-0001",
    "package": "pictures",
    "version": "1.0",
    "reviewed": "2026-12-22",
    "expires": "2027-01-15",
    "reason": "Never used.",
}
LAST_DAY = date(2027, 1, 15)


def _weakness(**changes: Any) -> dict[str, Any]:
    return {"id": "CVE-2026-0001", "fix_versions": [], "aliases": ["GHSA-aaaa"], **changes}


def _report(*weaknesses: dict[str, Any], version: str = "1.0") -> dict[str, Any]:
    return {
        "dependencies": [
            {"name": "harmless", "version": "3.0", "vulns": []},
            {"name": "pictures", "version": version, "vulns": list(weaknesses)},
        ]
    }


def test_nothing_found_passes() -> None:
    assert judge(_report(), [], LAST_DAY) == ([], [])


def test_a_weakness_nobody_reviewed_fails_even_beside_an_allowed_one() -> None:
    other = _weakness(id="CVE-2026-0002", aliases=[])
    failures, _ = judge(_report(_weakness(), other), [ENTRY], LAST_DAY)
    assert failures == ["not reviewed: pictures 1.0: CVE-2026-0002 (no repaired version yet)"]
    failures, _ = judge(_report(_weakness()), [], LAST_DAY)
    assert len(failures) == 1


def test_an_allowed_weakness_passes_until_its_last_day_and_not_a_day_longer() -> None:
    failures, notes = judge(_report(_weakness()), [ENTRY], LAST_DAY)
    assert failures == []
    assert "allowed until 2027-01-15" in notes[0]
    failures, _ = judge(_report(_weakness()), [ENTRY], LAST_DAY + timedelta(days=1))
    assert failures == ["its review expired on 2027-01-15: pictures 1.0: CVE-2026-0001, GHSA-aaaa"]


def test_the_same_weakness_under_its_other_name_is_the_same() -> None:
    renamed = _weakness(id="PYSEC-2026-9", aliases=["CVE-2026-0001"])
    assert judge(_report(renamed), [ENTRY], LAST_DAY)[0] == []


@pytest.mark.parametrize("change", [{"version": "1.1"}, {"package": "harmless"}])
def test_an_entry_counts_only_for_its_own_package_and_version(change: dict[str, str]) -> None:
    failures, notes = judge(_report(_weakness()), [{**ENTRY, **change}], LAST_DAY)
    assert len(failures) == 1
    assert "no longer found; remove it" in notes[0]


def test_as_soon_as_a_repaired_version_exists_the_entry_counts_for_nothing() -> None:
    failures, _ = judge(_report(_weakness(fix_versions=["1.1"])), [ENTRY], date(2026, 12, 23))
    assert failures == ["upgrade it now: pictures 1.0: CVE-2026-0001, GHSA-aaaa (repaired in 1.1)"]


def test_a_package_that_was_not_looked_up_fails() -> None:
    report = _report()
    report["dependencies"].append({"name": "unknown", "skip_reason": "not on PyPI"})
    assert judge(report, [], LAST_DAY)[0] == ["unknown was not looked up: not on PyPI"]
    assert judge({"dependencies": []}, [], LAST_DAY)[0] != []


@pytest.mark.parametrize("field", sorted(ENTRY))
def test_an_entry_that_leaves_something_out_is_refused(field: str) -> None:
    for broken in ({k: v for k, v in ENTRY.items() if k != field}, {**ENTRY, field: ""}):
        with pytest.raises(ValueError, match=field):
            read_allowlist(json.dumps({"weaknesses": [broken]}))


@pytest.mark.parametrize(
    ("status", "answer", "passes"),
    [
        (0, json.dumps(_report()), True),
        (1, json.dumps(_report(_weakness(id="CVE-2026-0002"))), False),
        (1, json.dumps(_report()), False),  # it says it failed, and not why
        (2, json.dumps(_report()), False),
        (1, "", False),
        (0, "{}", False),
        (0, "[]", False),
        (0, "no answer", False),
    ],
)
def test_only_an_answer_that_can_be_read_can_pass(
    monkeypatch: pytest.MonkeyPatch, status: int, answer: str, *, passes: bool
) -> None:
    def pip_audit(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        assert command[1:3] == ["-m", "pip_audit"]
        assert not [word for word in command if "ignore" in word]
        return subprocess.CompletedProcess(command, status, answer, "")

    monkeypatch.setattr(python_audit_gate.subprocess, "run", pip_audit)
    assert (main() == 0) is passes


# On 1 January 2027, for this one and no other: MarkX does not use the part with the fault.
THE_FOUNDER_DECIDED = {"CVE-2026-137940": date(2027, 2, 15)}


def test_the_list_itself_names_everything_and_allows_nothing_for_long() -> None:
    for entry in read_allowlist(ALLOWLIST.read_text(encoding="utf-8")):
        reviewed, expires = (date.fromisoformat(entry[k]) for k in ("reviewed", "expires"))
        latest = THE_FOUNDER_DECIDED.get(entry["id"], reviewed + timedelta(days=31))
        assert reviewed <= expires <= latest, entry["id"]


def test_ci_asks_this_gate() -> None:
    ci = CI.read_text(encoding="utf-8")
    assert ci.count("uv run python -m scripts.python_audit_gate\n") == 1
    assert "ignore-vuln" not in ci


def test_markx_never_uses_the_part_of_pillow_the_allowed_notice_is_about() -> None:
    """CVE-2026-137940 is about ImageMath and about TIFF pictures."""
    for folder in ("markx", "scripts", "migrations"):
        for file in (API_ROOT / folder).rglob("*.py"):
            assert "ImageMath" not in file.read_text(encoding="utf-8"), file
    program = (
        "import io, sys\n"
        "import markx.main, markx.worker\n"
        "from PIL import Image\n"
        "from markx.core.images import NotAnImage, render_webp, sanitize_image, decode_clean\n"
        "def picture(form, mode='RGB'):\n"
        "    out = io.BytesIO(); Image.new(mode, (64, 48)).save(out, form); return out.getvalue()\n"
        "for form in ('JPEG', 'PNG', 'WEBP'):\n"
        "    sanitize_image(picture(form))\n"
        "try:\n"
        "    sanitize_image(picture('TIFF', 'I'))\n"
        "except NotAnImage:\n"
        "    print('a TIFF is refused')\n"
        "print('PIL.ImageMath' in sys.modules, 'PIL._imagingmath' in sys.modules)\n"
    )
    answer = subprocess.run(
        [sys.executable, "-c", program], cwd=API_ROOT, capture_output=True, text=True, check=False
    )
    assert answer.stdout.split("\n")[:2] == ["a TIFF is refused", "False False"], answer.stderr
