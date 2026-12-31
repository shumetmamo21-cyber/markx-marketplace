"""D-112: three fixes found by the first launch on markx-server (2 December 2026).

1. The certificate's deploy hook. certbot checks, before it does anything,
   that a hook's first word is a program on the PATH; deploy.sh's hook began
   with the assignment `MARKX_COMPOSE_ENV=...` and certbot refused it ("Unable
   to find deploy-hook command MARKX_COMPOSE_ENV=... in the PATH"). Here the
   REAL certbot (a development dependency, at its locked version) is run by
   deploy.sh itself, for `certificate issue` and `certificate renew`, with
   its hook validation on, as on the server; only its folders and its ACME
   server are pointed into the test. Then certbot's own code runs the hook,
   as it does after a renewal, and the certificate is installed.
2. The API's start-up. With two processes uvicorn's parent kills a process
   that does not answer its health check in time (5 seconds by default),
   and importing the app took about 7 seconds on markx-server's one
   processor. The Compose file's own API command is run here, with two
   processes, against a stand-in app whose import keeps the interpreter
   busy for 12 seconds; every process must start and none may be killed.
   And launch.sh writes one process below 4 GB of memory.
3. File permissions. A checkout made with a strict umask (077) is readable
   by root only; launch.sh gives the code the modes the containers' users
   need. (The images themselves: the Containers job and the rehearsal build
   them from a checkout made with umask 077.)
"""

from __future__ import annotations

import os
import re
import shlex
import socket
import stat
import subprocess
import sys
import textwrap
import time
import urllib.request
from pathlib import Path

import pytest

from tests.deployment.test_d105_scripts import FAKE_DOCKER, Server, server  # noqa: F401

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "infra" / "production" / "compose.yaml"
LAUNCH = ROOT / "infra" / "production" / "launch.sh"
CERTBOT = Path(sys.executable).with_name("certbot")
HOST = "127-0-0-1.sslip.io"
HOOK_REFUSED = "Unable to find deploy-hook command"
as_root = pytest.mark.skipif(
    os.geteuid() != 0, reason="installs the key for uid 101, as root does on the server"
)

# The stand-in for docker of test_d105_scripts, with a running proxy (the
# certificate is issued over the proxy's port 80).
DOCKER_WITH_PROXY = FAKE_DOCKER.replace(
    'case "$args" in\n',
    'case "$args" in\n  *" ps --status running -q proxy "*) echo proxy-container-id; exit 0 ;;\n',
)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _certificate(folder: Path, host: str = HOST, days: int = 90) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(days),
         "-subj", f"/CN={host}", "-addext", f"subjectAltName=DNS:{host}",
         "-keyout", str(folder / "privkey.pem"), "-out", str(folder / "fullchain.pem")],
        check=True, capture_output=True,
    )  # fmt: skip


def _with_certbot(server: Server) -> Path:  # noqa: F811
    """`certbot` on the PATH is the real one, in the test's own folders.

    The wrapper adds only where certbot keeps its files and which ACME server
    it asks (a closed port: nothing leaves this machine); every argument
    deploy.sh gives, the hook included, reaches certbot unchanged, and its
    hook validation is on. The arguments are kept, one per line, in args.txt.
    """
    assert CERTBOT.exists(), "certbot is a development dependency (uv sync)"
    bin_dir = server.root / "bin"
    (bin_dir / "docker").write_text(DOCKER_WITH_PROXY)
    state = server.root / "letsencrypt"
    wrapper = bin_dir / "certbot"
    wrapper.write_text(
        textwrap.dedent(f"""\
        #!/bin/sh
        printf '%s\\n' "$@" > {shlex.quote(str(server.root / "args.txt"))}
        exec {shlex.quote(str(CERTBOT))} "$@" --config-dir {state}/config --work-dir {state}/work \\
          --logs-dir {state}/logs --server http://127.0.0.1:{_free_port()}/directory
    """)
    )
    wrapper.chmod(0o755)
    acme = server.root / "acme"
    (acme / ".well-known" / "acme-challenge").mkdir(parents=True)
    with (server.config / "compose.env").open("a") as env:
        env.write(f"MARKX_SITE_HOSTNAME={HOST}\nMARKX_TLS_RENEWAL=certbot\n"
                  f"MARKX_ACME_EMAIL=none\nMARKX_ACME_DIR={acme}\n")  # fmt: skip
    server.env.update(NO_PROXY="*", no_proxy="*")
    return server.root / "args.txt"


def _hook(args_file: Path) -> str:
    args = args_file.read_text().splitlines()
    return args[args.index("--deploy-hook") + 1]


def test_certbot_accepts_the_deploy_hook_when_a_certificate_is_issued(server: Server) -> None:  # noqa: F811
    args = _with_certbot(server)
    issued = server.deploy_sh("certificate", "issue")
    output = issued.stdout + issued.stderr
    assert HOOK_REFUSED not in output, output
    assert "--disable-hook-validation" not in args.read_text()
    # certbot went past its checks and asked the ACME server (closed here).
    assert "Connection refused" in output, output
    assert "certbot could not get a certificate" in output
    assert _hook(args).startswith("env MARKX_COMPOSE_ENV=")


def test_certbot_accepts_the_deploy_hook_when_a_certificate_is_renewed(server: Server) -> None:  # noqa: F811
    args = _with_certbot(server)
    _certificate(server.tls)
    renewed = server.deploy_sh("certificate", "renew")
    output = renewed.stdout + renewed.stderr
    assert HOOK_REFUSED not in output, output
    assert renewed.returncode == 0, output
    assert "No renewals were attempted" in output  # nothing is due in a new folder
    assert "--deploy-hook" in args.read_text().splitlines()
    assert "--disable-hook-validation" not in args.read_text()


@as_root
def test_the_hook_certbot_runs_installs_the_renewed_certificate(server: Server) -> None:  # noqa: F811
    args = _with_certbot(server)
    _certificate(server.tls, days=10)
    issued = server.deploy_sh("certificate", "issue")  # certbot first accepts the hook
    assert HOOK_REFUSED not in issued.stdout + issued.stderr, issued.stdout + issued.stderr
    hook = _hook(args)
    lineage = server.root / "letsencrypt" / "config" / "live" / HOST
    _certificate(lineage)
    # After a renewal certbot sets RENEWED_LINEAGE and runs the hook through
    # its own runner (certbot.compat.misc.execute_command_status: a shell).
    # MARKX_COMPOSE_ENV is NOT in this environment: the hook carries it, or
    # deploy.sh would read /etc/markx/compose.env.
    environment = {k: v for k, v in server.env.items() if k != "MARKX_COMPOSE_ENV"}
    environment["RENEWED_LINEAGE"] = str(lineage)
    ran = subprocess.run(
        [sys.executable, "-c",
         "import sys, os; from certbot.compat import misc; "
         "code, err, out = misc.execute_command_status('deploy-hook', sys.argv[1], env=dict(os.environ)); "
         "print(out); print(err, file=sys.stderr); sys.exit(code)", hook],
        env=environment, capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "cannot read /etc/markx/compose.env" not in ran.stdout + ran.stderr
    assert "installed: subject=CN" in ran.stdout, ran.stdout
    assert (server.tls / "fullchain.pem").read_bytes() == (lineage / "fullchain.pem").read_bytes()
    assert (server.tls / "privkey.pem").read_bytes() == (lineage / "privkey.pem").read_bytes()


# -- 2. the API's start-up ---------------------------------------------------------------------


def _compose_api_command(**settings: str) -> list[str]:
    """The api service's command in the production Compose file, with
    ${NAME:-default} filled in as Compose does: from `settings`, else the
    default."""
    text = COMPOSE.read_text()
    service = text[text.index("\n  api:\n") :]
    block = service[service.index("    command:\n") + len("    command:\n") :]
    words = []
    for line in block.splitlines():
        if line.strip().startswith("#"):
            continue
        item = re.fullmatch(r"      - (.+)", line)
        if item is None:
            break
        words.append(item.group(1))

    def fill(match: re.Match[str]) -> str:
        return settings.get(match.group(1), match.group(2))

    return [re.sub(r"\$\{([A-Z0-9_]+):-([^}]*)\}", fill, word) for word in words]


SLOW_APP = """\
# A stand-in for markx.main: its import keeps the interpreter busy for 12
# seconds (a C call that holds the interpreter lock, as loading a large app
# on one processor does), longer than uvicorn's default health check.
import ctypes

ctypes.PyDLL(None).sleep(12)


async def app(scope, receive, send):
    if scope["type"] != "http":
        return
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ready"})
"""


def test_the_compose_file_runs_one_api_process_unless_told_otherwise() -> None:
    command = _compose_api_command()
    assert command[:2] == ["uvicorn", "markx.main:app"]
    assert "--workers=1" in command
    assert "--timeout-worker-healthcheck=60" in command


def test_two_api_processes_survive_a_start_longer_than_uvicorns_health_check(
    tmp_path: Path,
) -> None:
    (tmp_path / "slowapp.py").write_text(SLOW_APP)
    port = _free_port()
    command = [
        "--host=127.0.0.1" if word.startswith("--host=") else
        f"--port={port}" if word.startswith("--port=") else
        "slowapp:app" if word == "markx.main:app" else word
        for word in _compose_api_command(MARKX_API_WORKERS="2")
    ]  # fmt: skip
    assert command[0] == "uvicorn"
    assert "--workers=2" in command
    log = tmp_path / "uvicorn.log"
    with log.open("w") as out:
        process = subprocess.Popen(
            [sys.executable, "-m", *command], cwd=tmp_path, stdout=out, stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONPATH": str(tmp_path), "NO_PROXY": "*", "no_proxy": "*"},
        )  # fmt: skip
        try:
            deadline = time.monotonic() + 45
            while log.read_text().count("Application startup complete") < 2:
                assert process.poll() is None, log.read_text()
                assert time.monotonic() < deadline, log.read_text()
                time.sleep(0.5)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as answer:
                assert answer.read() == b"ready"
            # A few more health checks, after the start.
            time.sleep(3)
        finally:
            process.terminate()
            process.wait(timeout=30)
    text = log.read_text()
    assert " died" not in text, text
    assert text.count("Started server process") == 2, text


def _sizes(mem_total_kb: str, processors: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "meminfo"
    path.write_text(mem_total_kb)
    return subprocess.run(
        ["bash", "-euc", f"source {shlex.quote(str(LAUNCH))}\n"
         'mem="$(machine_memory)"; sizes_for "$mem" "$(machine_processors)"'],
        env={"PATH": os.environ["PATH"], "MARKX_LAUNCH_REHEARSAL": "1",
             "MARKX_LAUNCH_MEMINFO": str(path), "MARKX_LAUNCH_PROCESSORS": processors},
        capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("mem_total_kb", "processors", "workers"),
    [
        (2_010_000, "2", "1"),  # an e2-small, as markx-server (2 GB)
        (3 * 1024 * 1024 - 1, "2", "1"),
        # D-199: from 4 GB on as many as there are processors, where each has its memory. (A machine sold
        # as 4 GB reports a little less, and had one before.)
        (3_900_000, "2", "2"),
        (3_900_000, "1", "1"),
        (8_140_000, "2", "2"),
        (16_400_000, "4", "4"),
    ],
)
def test_the_launch_writes_one_api_process_on_a_small_server(
    tmp_path: Path, mem_total_kb: int, processors: str, workers: str
) -> None:
    done = _sizes(f"MemTotal:       {mem_total_kb} kB\nMemFree: 1 kB\n", processors, tmp_path)
    assert done.returncode == 0, done.stderr
    assert f"MARKX_API_WORKERS={workers}" in done.stdout.splitlines()


def test_the_launch_stops_when_the_memory_cannot_be_read(tmp_path: Path) -> None:
    done = _sizes("nothing here\n", "2", tmp_path)
    assert done.returncode == 1
    assert "the server's memory could not be read" in done.stderr
    assert "ማህደረ ትውስታ" in done.stderr


def test_the_launch_uses_the_memory_rule_for_the_setting() -> None:
    made = LAUNCH.read_text().split("make_the_settings() {")[1].split("\n}\n")[0]
    assert re.search(r"^  give_each_its_share$", made, re.M)


# -- 3. file permissions -----------------------------------------------------------------------


def test_the_launch_makes_a_checkout_cloned_with_a_strict_umask_readable(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "infra" / "postgres").mkdir(parents=True)
    (source / "apps" / "api" / "markx").mkdir(parents=True)
    (source / "apps" / "api" / "markx" / "main.py").write_text("app = None\n")
    (source / "infra" / "postgres" / "bootstrap.sh").write_text("#!/bin/sh\n")
    (source / "infra" / "postgres" / "bootstrap.sh").chmod(0o755)
    git = [
        "git",
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@markx.invalid",
        "-c",
        "init.defaultBranch=main",
    ]
    subprocess.run([*git, "init", "-q", str(source)], check=True)
    subprocess.run([*git, "-C", str(source), "add", "-A"], check=True)
    subprocess.run([*git, "-C", str(source), "commit", "-q", "-m", "code"], check=True)
    checkout = tmp_path / "opt-markx"
    # The one-line launch command, run where root's umask is 077.
    subprocess.run(["bash", "-c", f"umask 077; git clone -q --branch main {source} {checkout}"],
                   check=True)  # fmt: skip
    main_py = checkout / "apps" / "api" / "markx" / "main.py"
    assert stat.S_IMODE(main_py.stat().st_mode) == 0o600  # what the API could not read

    done = subprocess.run(
        ["bash", "-c", f"source {shlex.quote(str(LAUNCH))}\ntake_the_code"],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "MARKX_LAUNCH_REHEARSAL": "1",
             "MARKX_LAUNCH_REPOSITORY": str(source), "MARKX_LAUNCH_DIR": str(checkout)},
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    for path in [checkout, *checkout.rglob("*")]:
        if path.is_symlink():
            continue
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode & 0o044 == 0o044, f"{path} is not readable by all: {mode:o}"
        assert mode & 0o022 == 0, f"{path} is writable by others: {mode:o}"
        if path.is_dir():
            assert mode & 0o011 == 0o011, f"{path} cannot be entered by all: {mode:o}"
    assert stat.S_IMODE(main_py.stat().st_mode) == 0o644
    bootstrap = checkout / "infra" / "postgres" / "bootstrap.sh"
    assert stat.S_IMODE(bootstrap.stat().st_mode) == 0o755
