"""D-199: at each launch every part of MarkX gets its share of the machine (infra/production/sizes.sh)."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
LAUNCH = ROOT / "infra/production/launch.sh"
COMPOSE = ROOT / "infra/production/compose.yaml"
# What Google's machines say of themselves: a little less memory than is sold.
SMALL, MEDIUM, STANDARD_2, STANDARD_4 = (1_990, 2), (3_920, 2), (7_950, 2), (15_990, 4)
# What the launch wrote once for 2 GB before D-199, and what the Compose file took for the rest.
AS_BEFORE = {
    "MARKX_API_WORKERS": "1", "MARKX_POSTGRES_MEMORY": "512m", "MARKX_API_MEMORY": "512m",
    "MARKX_WORKER_MEMORY": "352m", "MARKX_WEB_MEMORY": "288m", "MARKX_PROXY_MEMORY": "64m",
    "MARKX_BACKUP_MEMORY": "256m", "MARKX_MIGRATE_MEMORY": "384m",
}  # fmt: skip


def run(command: str, folder: Path, machine: tuple[int, int]) -> subprocess.CompletedProcess[str]:
    memory, processors = machine
    (folder / "meminfo").write_text(f"MemTotal:  {memory * 1024} kB\nMemFree: 1 kB\n")
    return subprocess.run(
        ["bash", "-euc", f"source {shlex.quote(str(LAUNCH))}\nid() {{ echo 0; }}; {command}"],
        env={"PATH": os.environ["PATH"], "MARKX_LAUNCH_REHEARSAL": "1",
             "MARKX_LAUNCH_CONFIG_DIR": str(folder), "MARKX_LAUNCH_MEMINFO": str(folder / "meminfo"),
             "MARKX_LAUNCH_PROCESSORS": str(processors)},
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip


def launch(folder: Path, machine: tuple[int, int]) -> tuple[dict[str, str], str]:
    done = run("give_each_its_share", folder, machine)
    assert done.returncode == 0, done.stderr
    return settings(folder), done.stdout


def settings(folder: Path) -> dict[str, str]:
    lines = (folder / "compose.env").read_text().splitlines()
    assert len({line.split("=", 1)[0] for line in lines}) == len(lines), "one line for each"
    return dict(line.split("=", 1) for line in lines)


def write(folder: Path, **values: str) -> None:
    (folder / "compose.env").write_text("".join(f"{k}={v}\n" for k, v in values.items()))


def mib(value: str) -> int:
    return int(re.fullmatch(r"(\d+)(?:m|MB)", value).group(1))  # type: ignore[union-attr]


def defaults_of_compose() -> dict[str, str]:
    return dict(re.findall(r"\$\{(MARKX_[A-Z_]+):-([^}]*)\}", COMPOSE.read_text()))


def test_on_todays_machine_nothing_is_different(tmp_path: Path) -> None:
    """The live server: 2 GB, and the lines that an earlier launch wrote. What each part gets now is
    what it got before, whether the launch had written it or the Compose file had taken it by itself."""
    write(tmp_path, MARKX_ENV="production", **AS_BEFORE)
    now, said = launch(tmp_path, SMALL)
    assert {k: now[k] for k in AS_BEFORE} == AS_BEFORE
    compose = defaults_of_compose()
    others = set(now) - set(AS_BEFORE) - {"MARKX_ENV", "MARKX_SIZES_WRITTEN"}
    assert len(others) == 14
    assert {k: now[k] for k in others} == {k: compose[k] for k in others}
    assert "different now" not in said
    # And what the Compose file takes for the database by itself is what PostgreSQL takes.
    assert (compose["MARKX_DB_SHARED_BUFFERS"], compose["MARKX_DB_CONNECTIONS"]) == ("128MB", "100")
    before = (tmp_path / "compose.env").read_bytes()
    launch(tmp_path, SMALL)
    assert (tmp_path / "compose.env").read_bytes() == before


@pytest.mark.parametrize(("machine", "processes"), [(MEDIUM, 2), (STANDARD_2, 2), (STANDARD_4, 4)])
def test_a_bigger_machine_is_used_from_its_first_launch_on(
    tmp_path: Path, machine: tuple[int, int], processes: int
) -> None:
    write(tmp_path, **AS_BEFORE)
    now, said = launch(tmp_path, machine)
    memory, processors = machine
    assert now["MARKX_API_WORKERS"] == now["MARKX_WEB_PROCESSES"] == str(processes)
    assert "different now" in said
    assert "MARKX_POSTGRES_MEMORY: 512m -> " in said
    parts = ("POSTGRES", "API", "WORKER", "WEB", "PROXY", "BACKUP")
    together = sum(mib(now[f"MARKX_{part}_MEMORY"]) for part in parts)
    # Nearly all of it, and never more than there is.
    assert memory * 0.85 < together < memory * 0.92
    for part in parts:
        assert mib(now[f"MARKX_{part}_MEMORY"]) > mib(AS_BEFORE[f"MARKX_{part}_MEMORY"])
    for part in ("POSTGRES", "API", "WEB", "WORKER", "PROXY"):
        assert float(now[f"MARKX_{part}_CPUS"]) <= processors
    # A process of the API never has less than the one of today.
    assert mib(now["MARKX_API_MEMORY"]) / processes >= 480
    assert mib(now["MARKX_DB_SHARED_BUFFERS"]) * 2 < mib(now["MARKX_POSTGRES_MEMORY"])
    # All processes and the worker can have all their connections, and somebody else has one too.
    assert int(now["MARKX_DB_CONNECTIONS"]) >= (processes + 1) * 30 + 20
    assert int(now["MARKX_POSTGRES_PIDS"]) > int(now["MARKX_DB_CONNECTIONS"])


def test_back_on_the_smaller_machine_everything_is_as_it_was(tmp_path: Path) -> None:
    write(tmp_path, **AS_BEFORE)
    small, _ = launch(tmp_path, SMALL)
    launch(tmp_path, STANDARD_4)
    assert launch(tmp_path, SMALL)[0] == small


def test_what_somebody_chose_by_hand_stays_on_every_machine(tmp_path: Path) -> None:
    write(tmp_path, **{**AS_BEFORE, "MARKX_WORKER_MEMORY": "400m", "MARKX_API_CPUS": "1.5"})
    for machine in (SMALL, MEDIUM, STANDARD_4, SMALL):
        now, said = launch(tmp_path, machine)
        assert (now["MARKX_WORKER_MEMORY"], now["MARKX_API_CPUS"]) == ("400m", "1.5")
        assert "chosen by hand, and kept: MARKX_WORKER_MEMORY=400m MARKX_API_CPUS=1.5" in said
        assert "WORKER_MEMORY" not in now["MARKX_SIZES_WRITTEN"]
    # Changed after a launch that had written it: from then on it is a person's.
    now, _ = launch(tmp_path, STANDARD_2)
    write(tmp_path, **{**now, "MARKX_DB_WORK_MEM": "64MB"})
    assert launch(tmp_path, STANDARD_4)[0]["MARKX_DB_WORK_MEM"] == "64MB"
    # The line taken away: the launch gives it its share again.
    now = settings(tmp_path)
    del now["MARKX_WORKER_MEMORY"]
    write(tmp_path, **now)
    assert launch(tmp_path, STANDARD_4)[0]["MARKX_WORKER_MEMORY"] == "768m"


def test_more_processors_by_hand_than_there_are_stop_the_launch_with_a_word(tmp_path: Path) -> None:
    """Docker would not start that part, and the site would be away."""
    write(tmp_path, **AS_BEFORE, MARKX_POSTGRES_CPUS="3.5")
    assert run("give_each_its_share", tmp_path, STANDARD_4).returncode == 0
    done = run("give_each_its_share", tmp_path, MEDIUM)
    assert done.returncode == 1
    assert (
        "MARKX_POSTGRES_CPUS=3.5, chosen by hand, and this machine has only 2 processors"
        in done.stderr
    )
    assert "በእጅ ተመርጧል" in done.stderr


def test_every_size_that_the_launch_writes_is_used(tmp_path: Path) -> None:
    (tmp_path / "compose.env").touch()
    now, _ = launch(tmp_path, STANDARD_2)
    assert set(now) - {"MARKX_SIZES_WRITTEN"} <= set(defaults_of_compose())
