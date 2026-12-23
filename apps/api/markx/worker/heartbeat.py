"""The worker's sign of life, and the container's check of it (D-091, D-128).

The running worker touches one file after every pass. Docker asks every 30
seconds whether that file is still young: `python -m markx.worker
--check-heartbeat`. Until D-128 that question started the whole application
first (its settings, the database layer, every job), only to look at the age
of one file. On the small live server the worker has half a processor, and
the check takes its time from that same half: during a launch it went over
its ten seconds three times, and a worker that worked was called unhealthy.

So this file needs nothing but Python itself, and must stay that way
(`tests/deployment/test_preflight_and_worker_heartbeat.py` looks at what the
check really loads). `markx/worker/__main__.py` asks here before it imports
anything else.
"""

from __future__ import annotations

import os
import time

# The same name `markx.core.config` reads (`worker_heartbeat_file`); in a
# container it is always set as an environment variable (the Compose file).
FILE_SETTING = "MARKX_WORKER_HEARTBEAT_FILE"

# A pass that has not finished for this long means the loop is hung (D-091).
# Generous on purpose: one pass may render pictures or rebuild search.
STALE_AFTER_SECONDS = 300.0


def is_fresh(path: str | os.PathLike[str], *, now: float | None = None) -> bool:
    """Whether the last pass finished within STALE_AFTER_SECONDS. A file from
    the future (the server's clock was set back) is as bad as an old one: a
    worker that works touches it again within seconds, a stuck one never."""
    try:
        touched = os.stat(path).st_mtime
    except OSError:
        return False
    return abs((time.time() if now is None else now) - touched) <= STALE_AFTER_SECONDS


def check() -> int:
    """The exit code of `--check-heartbeat`: 0 for a worker that works, 1 for
    one that is stuck, has not started, or was given no file to touch."""
    path = os.environ.get(FILE_SETTING)
    return 0 if path and is_fresh(path) else 1
