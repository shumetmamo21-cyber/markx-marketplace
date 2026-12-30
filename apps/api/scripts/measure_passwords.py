"""What a password costs, and what happens when many people sign in in the same moment (D-190).

    uv run python -m scripts.measure_passwords
    uv run python -m scripts.measure_passwords --people 50 --api http://127.0.0.1:8000 --pid PID

The first way measures this process alone: how long one password takes and how much memory, as
MarkX keeps it today and as it did before. The second asks a running API on this computer
(`MARKX_ENV=local`, with `MARKX_TRUSTED_PROXIES=127.0.0.1` so that everybody has an address of
their own): it makes that many accounts, lets them all sign in in the same moment, opens a page that
asks the database again and again meanwhile, and says how long each took. `--pid` is the API's
process, whose memory is read while they do. With `--one-address` all of them come from
one address, as behind a phone company, and one more person from elsewhere half a second later (60 at
the most, as many as may try from one address in an hour).

Never against a real server: it makes accounts.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

PASSWORD = "a password that nobody has"  # noqa: S105 (of accounts that this script makes)
ONE = """
import re, sys, time
from argon2 import PasswordHasher
t, m, p = map(int, sys.argv[1:])
peak = lambda: int(re.search(r"VmHWM:\\s+(\\d+)", open("/proc/self/status").read()).group(1)) / 1024
hasher, before = PasswordHasher(time_cost=t, memory_cost=m, parallelism=p), peak()
kept = hasher.hash("a password that nobody has")
took = []
for _ in range(20):
    began, busy = time.perf_counter(), time.process_time()
    hasher.verify(kept, "a password that nobody has")
    took.append((time.perf_counter() - began, time.process_time() - busy))
took.sort()
print(f"{took[10][0] * 1000:.0f} ms, {took[10][1] * 1000:.0f} ms of a processor, "
      f"{peak() - before:.0f} MiB")
"""


def one() -> None:
    from markx.core import security

    for name, hasher in (
        ("as today", security._password_hasher),
        ("before D-190", security._until_d190),
    ):
        said = subprocess.run(  # noqa: S603 (its own words, in a process of its own)
            [
                sys.executable, "-c", ONE,
                str(hasher.time_cost), str(hasher.memory_cost), str(hasher.parallelism),
            ],
            check=True, capture_output=True, text=True,
        )  # fmt: skip
        settings = f"m={hasher.memory_cost}, t={hasher.time_cost}, p={hasher.parallelism}"
        sys.stdout.write(f"one password {name} ({settings}): {said.stdout}")


def call(api: str, path: str, body: Any = None, address: str = "") -> int:
    request = urllib.request.Request(  # noqa: S310 (an address of this computer, checked below)
        f"{api}/api/v1{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json", "X-MarkX-Client": "web",
            **({"X-Forwarded-For": address} if address else {}),
        },
    )  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
            answer.read()
            return int(answer.status)
    except urllib.error.HTTPError as refused:
        return refused.code


def memory(pid: int) -> int:
    """MiB that the process has in use now."""
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS"):
            return int(line.split()[1]) // 1024
    return 0


def many(api: str, people: int, pid: int | None, *, one_address: bool = False) -> None:
    run = uuid.uuid4().hex[:8]
    who = [(f"{run}-{n}@example.com", f"10.{n // 250}.{n % 250}.7") for n in range(people + 1)]
    for email, address in who:
        said = call(
            api, "/auth/email/register",
            {"name": "Measured", "email": email, "password": PASSWORD, "language": "en",
             "bot_token": "test-human"},
            address,
        )  # fmt: skip
        if said != 201:
            sys.exit(f"no account could be made: {said}")
    one_more = who.pop()
    took: list[float] = []
    answers: list[int] = []
    pages: list[float] = []
    peak = [memory(pid)] if pid else [0]
    before, over = peak[0], threading.Event()
    together = threading.Barrier(people)

    def sign_in(email: str, address: str) -> None:
        together.wait()
        began = time.perf_counter()
        answers.append(
            call(api, "/auth/email/sign-in", {"email": email, "password": PASSWORD}, address)
        )
        took.append(time.perf_counter() - began)

    def look() -> None:
        while not over.is_set():
            began = time.perf_counter()
            call(api, "/healthz")
            pages.append(time.perf_counter() - began)
            time.sleep(0.02)

    def weigh() -> None:
        while pid and not over.is_set():
            peak[0] = max(peak[0], memory(pid))
            time.sleep(0.005)

    def from_elsewhere() -> None:
        time.sleep(0.5)  # the crowd stands in its line now
        began = time.perf_counter()
        right = {"email": one_more[0], "password": PASSWORD}
        said = call(api, "/auth/email/sign-in", right, one_more[1])
        elsewhere.append((said, time.perf_counter() - began))

    elsewhere: list[tuple[int, float]] = []
    if one_address:
        who = [(email, "10.98.0.7") for email, _ in who]
    beside = [threading.Thread(target=look), threading.Thread(target=weigh)]
    if one_address:
        beside.append(threading.Thread(target=from_elsewhere))
    crowd = [threading.Thread(target=sign_in, args=one) for one in who]
    for thread in [*beside, *crowd]:
        thread.start()
    for thread in crowd:
        thread.join()
    over.set()
    for thread in beside:
        thread.join()
    took.sort()
    pages.sort()
    counted = ", ".join(f"{answers.count(one)} times {one}" for one in sorted(set(answers)))
    sys.stdout.write(
        f"{people} in the same moment: {counted}; the middle one after "
        f"{statistics.median(took):.1f} s, the last one after {took[-1]:.1f} s\n"
        f"another page meanwhile: {statistics.median(pages) * 1000:.0f} ms in the middle, "
        f"{pages[-1] * 1000:.0f} ms at the most ({len(pages)} times)\n"
    )
    for said, waited in elsewhere:
        sys.stdout.write(
            f"somebody from elsewhere, half a second later: {said} after {waited:.1f} s\n"
        )
    if pid:
        sys.stdout.write(f"memory of the API: {before} MiB before, {peak[0]} MiB at the most\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--people", type=int, default=0)
    parser.add_argument("--pid", type=int)
    parser.add_argument("--one-address", action="store_true")
    asked = parser.parse_args()
    if not asked.api.startswith(("http://127.0.0.1:", "http://localhost:")):
        sys.exit("only an API on this computer")
    if asked.people:
        many(asked.api, asked.people, asked.pid, one_address=asked.one_address)
    else:
        one()


if __name__ == "__main__":
    main()
