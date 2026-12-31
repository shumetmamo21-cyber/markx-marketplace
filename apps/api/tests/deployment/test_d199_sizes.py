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


# Whoever runs these tests need not be the machine's administrator, who alone gives files away.
NO_ADMINISTRATOR = 'chown() { [[ $(/usr/bin/id -u) != 0 ]] || /usr/bin/chown "$@"; }'


def run(command: str, folder: Path, machine: tuple[int, int]) -> subprocess.CompletedProcess[str]:
    memory, processors = machine
    (folder / "meminfo").write_text(f"MemTotal:  {memory * 1024} kB\nMemFree: 1 kB\n")
    return subprocess.run(
        ["bash", "-euc", f"source {shlex.quote(str(LAUNCH))}\nid() {{ echo 0; }}\n{NO_ADMINISTRATOR}\n{command}"],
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
    assert len(others) == 15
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
    # A process of the API has nearly what the one of today has (512), and more from 6 GB on.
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


def test_more_processors_by_hand_than_there_are_become_those_that_there_are(tmp_path: Path) -> None:
    """Docker would not start that part, and the founder has only a phone to change a file with."""
    write(tmp_path, **AS_BEFORE, MARKX_POSTGRES_CPUS="3.5")
    assert launch(tmp_path, STANDARD_4)[0]["MARKX_POSTGRES_CPUS"] == "3.5"
    now, said = launch(tmp_path, MEDIUM)
    assert now["MARKX_POSTGRES_CPUS"] == "2.0"
    assert "MARKX_POSTGRES_CPUS=3.5" in said
    assert "ዝቅ ተደርጓል" in said


@pytest.mark.parametrize("machine", [MEDIUM, STANDARD_2, STANDARD_4, (6_800, 8), (63_000, 32)])
def test_what_depends_on_a_value_by_hand_follows_it(
    tmp_path: Path, machine: tuple[int, int]
) -> None:
    """Else the database is killed again and again: two gigabytes of buffers in a box of 768 MB."""

    def with_(**values: str) -> dict[str, str]:
        write(tmp_path, **{**AS_BEFORE, **values})
        now = launch(tmp_path, machine)[0]
        assert {k: now[k] for k in values} == values
        # Whatever was chosen, these hold.
        postgres, apis = mib(now["MARKX_POSTGRES_MEMORY"]), int(now["MARKX_API_WORKERS"])
        assert postgres >= 512
        assert mib(now["MARKX_DB_SHARED_BUFFERS"]) * 3 < postgres
        assert mib(now["MARKX_DB_CACHE"]) < postgres
        assert int(now["MARKX_DB_CONNECTIONS"]) >= (apis + 1) * 30 + 20
        assert mib(now["MARKX_API_MEMORY"]) >= apis * 480
        assert mib(now["MARKX_WEB_MEMORY"]) >= int(now["MARKX_WEB_PROCESSES"]) * 288
        return now

    with_()
    with_(MARKX_POSTGRES_MEMORY="768m")
    assert with_(MARKX_API_MEMORY="600m")["MARKX_API_WORKERS"] == "1"
    assert with_(MARKX_WEB_MEMORY="400m")["MARKX_WEB_PROCESSES"] == "1"
    if (
        machine != MEDIUM
    ):  # six processes do not fit beside the rest there; nobody would choose that
        assert mib(with_(MARKX_API_WORKERS="6")["MARKX_API_MEMORY"]) >= 6 * 480


def test_a_line_that_a_person_added_at_the_end_counts(tmp_path: Path) -> None:
    """Docker Compose takes the last line of a key, and so does the launch."""
    write(tmp_path, **AS_BEFORE)
    with (tmp_path / "compose.env").open("a") as file:
        file.write("MARKX_WEB_MEMORY=400m\n")
    done = run("give_each_its_share", tmp_path, MEDIUM)
    assert done.returncode == 0, done.stderr
    assert "kept: MARKX_WEB_MEMORY=400m" in done.stdout
    lines = [x for x in (tmp_path / "compose.env").read_text().splitlines() if "WEB_MEMORY" in x]
    assert lines == ["MARKX_WEB_MEMORY=400m"]
    # Taken away again, as the runbook says: it is reckoned anew, and no older line comes to light.
    now = settings(tmp_path)
    del now["MARKX_WEB_MEMORY"]
    write(tmp_path, **now)
    assert launch(tmp_path, STANDARD_2)[0]["MARKX_WEB_MEMORY"] == "896m"


@pytest.mark.parametrize(
    ("written", "means"),
    [("768m", 768), ("768M", 768), ("768mb", 768), ("768MB", 768), ("768MiB", 768), ("768 m", 768),
     ('"768m"', 768), ("'768m'", 768), ("768m # small", 768), ("768m  ", 768), ("1g", 1024),
     ("1.5g", 1536), ("0.75g", 768), ("786432k", 768), ("805306368", 768), ("805306368b", 768),
     ("1GiB", 1024), ("1t", 1048576), ("0", None), ("what", 512)],
)  # fmt: skip
def test_a_size_is_read_as_docker_reads_it(tmp_path: Path, written: str, means: int | None) -> None:
    write(tmp_path, **AS_BEFORE, MARKX_POSTGRES_CPUS='"3.5"')
    with (tmp_path / "compose.env").open("a") as file:
        file.write(f"MARKX_POSTGRES_MEMORY={written}\n")
    done = run("give_each_its_share", tmp_path, STANDARD_4)
    assert done.returncode == 0, done.stderr
    assert "kept: " in done.stdout
    buffers = mib(settings(tmp_path)["MARKX_DB_SHARED_BUFFERS"])
    # 0 is no limit: then it is what the machine gives. Never nothing, with which it would not start.
    assert buffers == (means // 4 if means else 2_189)
    assert settings(tmp_path)["MARKX_POSTGRES_CPUS"] in ('"3.5"', "3.5")
    assert run("give_each_its_share", tmp_path, MEDIUM).returncode == 0
    assert settings(tmp_path)["MARKX_POSTGRES_CPUS"] == "2.0"


def test_large_queries_have_room_to_share(tmp_path: Path) -> None:
    write(tmp_path, **AS_BEFORE)
    assert launch(tmp_path, SMALL)[0]["MARKX_DB_SHM"] == "256m"
    now, _ = launch(tmp_path, STANDARD_2)
    assert (now["MARKX_DB_SHM"], now["MARKX_DB_WORK_MEM"]) == ("1024m", "16MB")


def test_a_new_version_of_the_sizes_alone_is_used_at_once(tmp_path: Path) -> None:
    """The launch starts itself again when main has a newer copy: of this file as well."""
    folder = tmp_path / "code/infra/production"
    folder.mkdir(parents=True)
    for name in ("launch.sh", "sizes.sh"):
        (folder / name).write_text((LAUNCH.parent / name).read_text())
    script = f"""
      launch_dir={tmp_path}/code; log_dir={tmp_path}/log
      check_the_server() {{ :; }}; install() {{ mkdir -p "$log_dir"; }}; read_the_token() {{ exit 7; }}
      take_the_code() {{ :; }}
      exec() {{ echo "STARTED AGAIN"; exit 0; }}
      main
    """
    assert run(script, tmp_path, SMALL).returncode == 7  # the same: it goes on
    with (folder / "sizes.sh").open("a") as file:
        file.write("# newer\n")
    assert "STARTED AGAIN" in run(script, tmp_path, SMALL).stdout


def test_every_size_that_the_launch_writes_is_used(tmp_path: Path) -> None:
    (tmp_path / "compose.env").touch()
    now, _ = launch(tmp_path, STANDARD_2)
    assert set(now) - {"MARKX_SIZES_WRITTEN"} <= set(defaults_of_compose())


RUNBOOK = ROOT / "docs/runbooks/a-bigger-machine.md"


@pytest.mark.parametrize(
    ("kind", "refuses", "said"),
    [
        ("e2-medium", False, "READY"),
        ("e2-medium", True, "NOT CHANGED"),
        ("e2-standard-4", False, "THE SERVER STANDS STILL"),
        ("e2-mediun", False, "STOP: no such machine"),
        ("e2-standard-32", False, "STOP: no such machine"),
    ],
)
def test_the_lines_of_the_runbook_say_what_happened(
    tmp_path: Path, kind: str, refuses: bool, said: str
) -> None:
    lines = RUNBOOK.read_text().split("```bash\n")[1].split("```")[0]
    assert "KIND=e2-medium\n" in lines
    (tmp_path / "bin").mkdir()
    google = tmp_path / "bin/gcloud"
    google.write_text(f"""#!/bin/bash
echo "$*" >> {tmp_path}/calls
case "$*" in
  *natIP*) echo 35.234.81.91 ;;
  *"addresses list"*) echo 35.234.81.91 ;;
  *set-machine-type*) {"exit 1" if refuses else f'echo "${{@: -1}}" | sed "s/.*=//" > {tmp_path}/kind'} ;;
  *"machineType,status"*) echo "https://google/machineTypes/$(cat {tmp_path}/kind)  {"TERMINATED" if "STILL" in said else "RUNNING"}" ;;
esac
""")
    google.chmod(0o755)
    (tmp_path / "kind").write_text("e2-small\n")
    done = subprocess.run(
        ["bash", "-c", lines.replace("KIND=e2-medium\n", f"KIND={kind}\n")], capture_output=True, text=True,
        check=False, env={"PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}, timeout=30,
    )  # fmt: skip
    assert done.stdout.splitlines()[-1].startswith(said), done.stdout + done.stderr
    if said.startswith("STOP"):
        assert "instances stop" not in (tmp_path / "calls").read_text()
