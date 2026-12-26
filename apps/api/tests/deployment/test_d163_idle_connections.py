"""D-163: who ends an idle connection to the API. Whoever stands in front of it (nginx on the
server, Node in the journeys) keeps connections and sends the next press on one of them. The
API must keep them longer: one that it ends in the same moment takes that press with it."""

from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
FLAG = "--timeout-keep-alive"
# The agent of Node, which passes the journeys' calls on, ends an idle one after this time.
NODE_SECONDS = 5


def _nginx_seconds() -> int:
    conf = (ROOT / "infra/production/nginx/nginx.conf").read_text(encoding="utf-8")
    upstream = re.search(r"upstream markx_api \{(.*?)\n    \}", conf, re.DOTALL)
    assert upstream
    seconds = re.search(r"^\s*keepalive_timeout (\d+)s;", upstream.group(1), re.MULTILINE)
    assert seconds
    return int(seconds.group(1))


def _image() -> list[str]:
    text = (ROOT / "apps/api/Dockerfile").read_text(encoding="utf-8")
    command = re.findall(r"^CMD (\[.*\])$", text, re.MULTILINE)[-1]
    return [str(word) for word in json.loads(command)]


def test_the_api_keeps_an_idle_connection_longer_than_whoever_stands_in_front() -> None:
    image = _image()
    kept = int(image[image.index(FLAG) + 1])
    compose = (ROOT / "infra/production/compose.yaml").read_text(encoding="utf-8")
    on_the_server = re.findall(rf"^\s*- {FLAG}=(\d+)$", compose, re.MULTILINE)
    assert on_the_server == [str(kept)]
    assert kept >= _nginx_seconds() + 10
    assert kept >= NODE_SECONDS + 10


def test_the_server_does_what_the_command_says() -> None:
    """A connection that rests longer than uvicorn's own five seconds still carries a call."""
    image = _image()
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    command = [
        sys.executable, "-m", "uvicorn", "tests.deployment.idle_app:app", "--host", "127.0.0.1",
        "--port", str(port), "--log-level", "error", "--lifespan", "off",
        FLAG, image[image.index(FLAG) + 1],
    ]  # fmt: skip
    server = subprocess.Popen(command, cwd=ROOT / "apps/api")
    try:
        for _ in range(100):
            try:
                line = socket.create_connection(("127.0.0.1", port), timeout=5)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("the server did not start")
        with line:
            for rest in (0.0, 6.0):
                time.sleep(rest)
                line.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\nhi")
                assert line.recv(4096).startswith(b"HTTP/1.1 204")
    finally:
        server.terminate()
        server.wait(10)
