"""The security check fetches its scanner also when a connection breaks (D-150).

The step's own `curl` commands, taken from the workflow, against a server that breaks the
first connections, as GitHub's machine met it on 24 December 2026. It fails on the step as it
was before.
"""

from __future__ import annotations

import re
import socket
import struct
import subprocess
import threading
from pathlib import Path

CI = Path(__file__).resolve().parents[4] / ".github" / "workflows" / "ci.yml"
BREAKS = 2


def _serve(listener: socket.socket, asked: list[str]) -> None:
    broken: dict[str, int] = {}
    while True:
        try:
            connection, _ = listener.accept()
        except OSError:
            return
        with connection:
            path = connection.recv(4096).decode().split(" ")[1]
            asked.append(path)
            broken[path] = broken.get(path, 0) + 1
            if broken[path] <= BREAKS:
                # Closed with a reset, in the middle of the answer.
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                continue
            body = b"the file"
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s"
                % (len(body), body)
            )


def test_the_scanner_is_fetched_again_when_the_connection_breaks(tmp_path: Path) -> None:
    commands = re.findall(r"^ +(curl .*\$base/.*)$", CI.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(commands) == 2
    listener = socket.create_server(("127.0.0.1", 0))
    asked: list[str] = []
    server = threading.Thread(target=_serve, args=(listener, asked), daemon=True)
    server.start()
    try:
        # Everything as the step has it, but for the wait between two tries.
        script = "\n".join(re.sub(r"--retry-delay \d+", "--retry-delay 1", c) for c in commands)
        done = subprocess.run(
            ["bash", "-e", "-c", script], cwd=tmp_path, capture_output=True, text=True,
            timeout=60, check=False,
            env={"PATH": "/usr/bin:/bin", "NO_PROXY": "*", "name": "scanner.tar.gz",
                 "GITLEAKS_VERSION": "1", "base": f"http://127.0.0.1:{listener.getsockname()[1]}"},
        )  # fmt: skip
    finally:
        # `close` alone leaves the thread waiting, and it then takes, and resets, connections of
        # the tests that come after this one (D-168). `shutdown` wakes it, and it ends.
        listener.shutdown(socket.SHUT_RDWR)
        server.join(timeout=10)
        listener.close()
    assert not server.is_alive()
    assert done.returncode == 0, done.stderr
    assert len(asked) == 2 * (BREAKS + 1)
    assert {f.name: f.read_text() for f in tmp_path.iterdir()} == {
        "scanner.tar.gz": "the file", "gitleaks_1_checksums.txt": "the file"}  # fmt: skip
