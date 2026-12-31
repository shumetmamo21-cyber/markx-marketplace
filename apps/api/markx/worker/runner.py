"""The worker's loop (blueprint F.8). Start it with `python -m markx.worker`.

One pass (`run_once`) runs every scheduled job that is due and then drains
the outbox. The process repeats that pass until it is told to stop. Any number
of workers may run side by side; the database decides who does what.

The running worker drains at most one batch (100 messages) per pass, so under
a backlog the scheduled jobs still run every few seconds; when a batch was
full it starts the next pass at once. While a mail server keeps it waiting
they run at least every minute and a half (`outbox.EMAIL_SECONDS_PER_PASS`,
D-122). `--once` drains everything that is due (D-082).
"""

from __future__ import annotations

import logging
import signal
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.exc import OperationalError

from markx.core.config import get_config
from markx.core.logging import configure_logging
from markx.worker import heartbeat, outbox
from markx.worker import jobs as scheduled

logger = logging.getLogger("markx.worker")


@dataclass(frozen=True, slots=True)
class PassReport:
    jobs: list[scheduled.JobOutcome]
    outbox: outbox.DrainReport
    # Why the outbox could not be drained at all, if it could not (D-079).
    drain_error: str | None = None

    @property
    def more(self) -> bool:
        return any(job.more for job in self.jobs)

    @property
    def ok(self) -> bool:
        """Every due job ran and the outbox was drained. A message that failed
        and will be retried is the outbox working, not the pass failing."""
        return self.drain_error is None and all(job.ok for job in self.jobs)


def _together(
    before: list[scheduled.JobOutcome], pieces: list[scheduled.JobOutcome]
) -> list[scheduled.JobOutcome]:
    """One outcome for each job, with what all its pieces did."""
    then = {one.name: one for one in pieces}
    return [
        one if (next_ := then.get(one.name)) is None
        else replace(next_, result=(one.result or 0) + (next_.result or 0))
        for one in before
    ]  # fmt: skip


def run_once(
    now: datetime | None = None,
    *,
    jobs: Sequence[scheduled.Job] = scheduled.JOBS,
    handlers: Mapping[str, outbox.Handler] = outbox.HANDLERS,
    outbox_limit: int | None = outbox.DEFAULT_BATCH,
) -> PassReport:
    """One pass. `now` is passed in, so tests move time instead of sleeping.

    Without it, the outbox is drained as of the moment the jobs finished: a
    message a job queued in this pass (an alert, say) is stamped with the
    database's time inside the job, after the pass began, and still goes out
    in this pass (D-082). `outbox_limit=None` drains everything due."""
    outcomes = scheduled.run_due_jobs(now or datetime.now(UTC), jobs)
    if outbox_limit is None:
        # Everything that is due: also the pieces that follow (D-193).
        again = [job for job in jobs if any(one.name == job.name and one.more for one in outcomes)]
        while again:
            pieces = scheduled.run_due_jobs(now or datetime.now(UTC), again)
            outcomes = _together(outcomes, pieces)
            going_on = {one.name for one in pieces if one.more}
            again = [job for job in again if job.name in going_on]
    try:
        drained = outbox.drain(now or datetime.now(UTC), limit=outbox_limit, handlers=handlers)
    except Exception as exc:
        # Only the dispatcher's own bookkeeping can raise here (the database
        # went away). A failing handler is caught per row.
        logger.exception("could not drain the outbox")
        return PassReport(
            jobs=outcomes, outbox=outbox.DrainReport(), drain_error=f"{type(exc).__name__}: {exc}"
        )
    return PassReport(jobs=outcomes, outbox=drained)


# The container's check itself needs none of what this file loads (D-128).
HEARTBEAT_STALE_AFTER_SECONDS = heartbeat.STALE_AFTER_SECONDS


def touch_heartbeat(path: Path | None) -> None:
    """Record that a pass just finished. Never stops the worker: a full or
    read-only disk is reported by the container check, not by a crash."""
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError:
        logger.warning("could not write the worker heartbeat file", exc_info=True)


def heartbeat_is_fresh(path: Path, *, now: float | None = None) -> bool:
    """Whether the last pass finished within HEARTBEAT_STALE_AFTER_SECONDS."""
    return heartbeat.is_fresh(path, now=now)


def _look_whether_it_was_away(stop: threading.Event, pause: float, tries: int = 6) -> None:
    """Before an order expires (D-201). While the database does not answer there is no first pass
    either: it is asked again for as long as that lasts. Any other trouble does not keep the worker
    from its work for ever."""
    while not stop.is_set():
        try:
            scheduled.after_a_pause()
            return
        except OperationalError:
            logger.warning("the database does not answer yet; no order expires until it does")
        except Exception:
            logger.exception("could not see whether the worker was away")
            tries -= 1
            if tries <= 0:
                return
        stop.wait(pause)


def run_forever(stop: threading.Event | None = None) -> None:
    config = get_config()
    stop = stop or threading.Event()
    logger.info("worker started", extra={"poll_seconds": config.worker_poll_seconds})
    touch_heartbeat(config.worker_heartbeat_file)
    before = outbox.told_to_stop.set(stop)
    try:
        _look_whether_it_was_away(stop, config.worker_poll_seconds)
        while not stop.is_set():
            report = run_once()
            touch_heartbeat(config.worker_heartbeat_file)
            # A full batch, or a job that did a piece of its work, means more is waiting: go
            # again without the pause.
            if report.outbox.handled < outbox.DEFAULT_BATCH and not report.more:
                stop.wait(config.worker_poll_seconds)
    finally:
        outbox.told_to_stop.reset(before)
    logger.info("worker stopped")


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m markx.worker", description=__doc__)
    parser.add_argument(
        "--once",
        action="store_true",
        help="run the due jobs, handle every due outbox message, and exit",
    )
    parser.add_argument(
        "--check-heartbeat",
        action="store_true",
        help="exit 0 if the running worker finished a pass recently (a container "
        "health check; needs MARKX_WORKER_HEARTBEAT_FILE), else 1",
    )
    arguments = parser.parse_args(argv)

    if arguments.check_heartbeat:
        # `python -m markx.worker --check-heartbeat` never comes this far
        # (`__main__.py`); this answers whoever calls `main` itself.
        return heartbeat.check()

    configure_logging(get_config().log_level)
    for warning in get_config().startup_warnings():
        logger.warning(warning)
    if arguments.once:
        # Everything that is due, however many batches that is (D-082).
        report = run_once(outbox_limit=None)
        logger.info(
            "worker pass finished",
            extra={
                "jobs": [o.name for o in report.jobs],
                "outbox_done": report.outbox.done,
                "outbox_retried": report.outbox.retried,
                "outbox_failed": report.outbox.failed,
                "failed_jobs": [o.name for o in report.jobs if not o.ok],
                "drain_error": report.drain_error,
            },
        )
        # A pass that could not do its work says so to whoever started it (a
        # script, a scheduler, a container check): exit 1 (D-079).
        return 0 if report.ok else 1
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        # Finish the row in hand, then leave: nothing is cut off mid-transaction.
        signal.signal(signum, lambda *_: stop.set())
    run_forever(stop)
    return 0
