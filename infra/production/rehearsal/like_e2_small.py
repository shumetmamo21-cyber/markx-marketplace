"""Holds a control group to the processor of Google's e2-small (D-170), until it is stopped.
Or to that of an e2-medium (D-199): each processor at 50% for good, and both at 100% for 120 seconds.

Google's page on general-purpose machines (read on 27 December 2026) says: two processors, each at
25% of its time for good, together half a processor; for a short while each may work at 100%, "60
seconds" when both do, by a "token bucket". So there is a store of 60 x (2 - 0.5) = 90 seconds. It
fills with half a second in each second and is emptied by the work that is done. While something is
in it the group may use both processors, and once it is empty, half of one.

    python3 like_e2_small.py /sys/fs/cgroup/cpu/markxcrowd    (or /sys/fs/cgroup/markxcrowd.slice)
    python3 like_e2_small.py GROUP e2-medium [empty]          (empty: the store is used up already)
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

AT_MOST = 2.0
# For good, and in the store.
MACHINES = {"e2-small": (0.5, 90.0), "e2-medium": (1.0, 120.0)}
PERIOD = 100_000


class Group:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.old = not (path / "cpu.max").exists()  # control groups of version 1
        usage = Path("/sys/fs/cgroup/cpuacct") / path.name / "cpuacct.usage"
        self.usage = usage if self.old else path / "cpu.stat"
        # What each service may use, which in version 1 is never more than the group may.
        self.services: dict[Path, int] = {}
        self._look_for_services()

    def _look_for_services(self) -> None:
        """Those that are there now, each with what it had when it was first seen."""
        for one in self.path.iterdir() if self.old else ():
            if one.is_dir() and one not in self.services:
                self.services[one] = int((one / "cpu.cfs_quota_us").read_text())

    def used(self) -> float:
        text = self.usage.read_text()
        return int(text) / 1e9 if self.old else int(text.split("usage_usec ")[1].split()[0]) / 1e6

    def may_use(self, processors: float) -> None:
        quota = int(processors * PERIOD)
        self._look_for_services()
        if not self.old:
            (self.path / "cpu.max").write_text(f"{quota} {PERIOD}")
            return
        group = self.path / "cpu.cfs_quota_us"
        less = quota < int(group.read_text())
        if not less:
            group.write_text(str(quota))
        for service, own in self.services.items():
            if service.exists():
                (service / "cpu.cfs_quota_us").write_text(
                    str(min(own, quota) if own > 0 else quota)
                )
        if less:
            group.write_text(str(quota))


def main() -> None:
    group = Group(Path(sys.argv[1]))
    for_good, full = MACHINES[sys.argv[2] if len(sys.argv) > 2 else "e2-small"]
    store, before, then = 0.0 if "empty" in sys.argv else full, group.used(), time.monotonic()
    now_may = 0.0
    while True:
        may = AT_MOST if store > 0 else for_good
        if may != now_may:
            group.may_use(may)
            print(f"{time.strftime('%H:%M:%S')} may use {may} processors", flush=True)  # noqa: T201
            now_may = may
        time.sleep(0.5)
        used, now = group.used(), time.monotonic()
        store = min(full, store + for_good * (now - then) - (used - before))
        # Once empty it must fill a little before the next burst: "only possible periodically".
        store = max(store, -5.0) if may == AT_MOST else store
        before, then = used, now


if __name__ == "__main__":
    main()
