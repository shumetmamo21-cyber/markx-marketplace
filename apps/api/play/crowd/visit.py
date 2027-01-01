"""The crowd: people who look around and people who order, all at the same moment.

Each person is a thread with a browser's habits: a page, then what the page asks for, side by side;
the site's own files once and never again; a pause to read. The time of a page is until all of it
is there. Only Python's own library is needed, so it runs on any machine beside the stack.

    python3 visit.py --seed seed.json --out seen.json --connect 172.18.0.2:8443 \\
        --host markx.example.invalid --ca fullchain.pem --look 50 --order 10 --minutes 10 \\
        [--from-addresses 172.18.0.101-172.18.0.160]
"""

from __future__ import annotations

import argparse
import gzip
import http.client
import json
import random
import re
import secrets
import socket
import ssl
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

STATIC = re.compile(r'(?:src|href)="(/_next/static/[^"]+)"')
AT_ONCE = 6  # so many answers a browser waits for side by side
JSON = {"Accept": "application/json", "X-MarkX-Client": "web"}


@dataclass
class Page:
    who: int
    kind: str
    began: float
    seconds: float
    asked: int
    statuses: dict[str, int]


@dataclass
class Seen:
    """What everybody saw, and what each order said."""

    pages: list[Page] = field(default_factory=list)
    orders: list[dict[str, Any]] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    troubles: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


class Wire:
    """One kept connection, from an address of its own."""

    def __init__(self, crowd: Crowd, source: str | None) -> None:
        self.crowd, self.source = crowd, source
        self.http: http.client.HTTPSConnection | None = None
        self.set_cookies: list[
            str
        ] = []  # of the last answer, for whoever keeps them (`evening.py`)

    def ask(self, method: str, path: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:  # fmt: skip
        for again in (False, True):
            if self.http is None:
                self.http = self._open()
            try:
                self.http.request(method, path, body=body, headers=headers)
                answer = self.http.getresponse()
                data = answer.read()
            except (http.client.HTTPException, OSError):
                self.http.close()
                self.http = None
                # A kept connection may have ended meanwhile; a browser asks once more, and an
                # order carries its key, so nothing is done twice.
                if again:
                    raise
                continue
            self.set_cookies = answer.headers.get_all("Set-Cookie") or []
            if answer.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(data)
            return answer.status, data
        raise AssertionError

    def _open(self) -> http.client.HTTPSConnection:
        host, port = self.crowd.connect
        source = (self.source, 0) if self.source else None
        raw = socket.create_connection((host, port), timeout=30, source_address=source)
        made = http.client.HTTPSConnection(self.crowd.host, timeout=30, context=self.crowd.tls)
        made.sock = self.crowd.tls.wrap_socket(raw, server_hostname=self.crowd.host)
        return made


class Person:
    def __init__(self, crowd: Crowd, number: int, source: str | None) -> None:
        self.crowd, self.number = crowd, number
        self.chance = random.Random(number)  # noqa: S311 (not a secret)
        self.wires = [Wire(crowd, source) for _ in range(AT_ONCE)]
        self.pool = ThreadPoolExecutor(AT_ONCE)
        self.free = threading.Semaphore(AT_ONCE)
        self.idle = list(self.wires)
        self.lock = threading.Lock()
        self.has: set[str] = set()  # the site's files that this browser keeps
        self.cookies: dict[str, str] = {}
        self.csrf = ""
        self.language = "am" if number % 3 else "en"

    # -- asking ---------------------------------------------------------------------------------

    def ask(self, method: str, path: str, body: Any = None, **headers: str) -> tuple[int, bytes]:
        sent = {
            "Host": self.crowd.host, "User-Agent": "crowd", "Accept-Encoding": "gzip",
            "Accept-Language": self.language, **headers,
        }  # fmt: skip
        if self.cookies:
            sent["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            sent |= {"Content-Type": "application/json", "X-CSRF-Token": self.csrf}
        with self.lock:
            wire = self.idle.pop() if self.idle else Wire(self.crowd, self.wires[0].source)
        try:
            return wire.ask(method, path, sent, data)
        finally:
            with self.lock:
                self.idle.append(wire)

    def page(self, kind: str, path: str, *then: str) -> bytes:
        """A page and what it asks for: its files, and what its scripts ask the program for."""
        began = time.monotonic()
        counted: dict[str, int] = {}
        html = b""
        asked = 1
        try:
            status, html = self.ask("GET", path, Accept="text/html")
            counted[str(status)] = 1
            files = [one for one in dict.fromkeys(STATIC.findall(html.decode("utf-8", "replace"))) if one not in self.has]  # fmt: skip
            self.has.update(files)
            jobs = [self.pool.submit(self.ask, "GET", one) for one in files]
            jobs += [self.pool.submit(self.ask, "GET", one, **JSON) for one in then]
            for job in jobs:
                asked += 1
                got = str(job.result()[0])
                counted[got] = counted.get(got, 0) + 1
        except Exception as trouble:
            counted["none"] = counted.get("none", 0) + 1
            with self.crowd.seen.lock:
                self.crowd.seen.troubles.append(f"{kind} {path}: {type(trouble).__name__} {trouble}")  # fmt: skip
        with self.crowd.seen.lock:
            self.crowd.seen.pages.append(
                Page(
                    self.number, kind, began - self.crowd.began, time.monotonic() - began, asked,
                    counted,
                )
            )  # fmt: skip
        return html

    def reads(self, low: float, high: float) -> bool:
        """A pause to read. False when it is time to go home."""
        return not self.crowd.over.wait(self.chance.uniform(low, high))

    # -- somebody who looks around --------------------------------------------------------------

    def looks_around(self) -> None:
        lang, seed = self.language, self.crowd.seed
        self.reads(0, 8)  # they do not all come in the same second
        while not self.crowd.over.is_set():
            self.page("home", f"/{lang}")
            if not self.reads(*self.crowd.pause):
                return
            good = self.chance.choice(seed["look"])
            self.page("category", f"/{lang}/c/{good['category']}")
            if not self.reads(*self.crowd.pause):
                return
            typed = self.chance.choice(seed["searches"])
            self._types(typed)
            self.page("search", f"/{lang}/search?q={quote(typed)}")
            for _ in range(self.chance.randint(1, 3)):
                if not self.reads(*self.crowd.pause):
                    return
                good = self.chance.choice(seed["look"])
                self.page("product", f"/{lang}/p/{good['slug']}")
            if not self.reads(*self.crowd.pause):
                return
            self.page("shop", f"/{lang}/s/{good['shop']}")
            if not self.reads(*self.crowd.pause):
                return

    def _types(self, words: str) -> None:
        """What a search box asks for while somebody types: after every few letters."""
        for end in range(2, len(words), 3):
            if not self.reads(0.4, 1.2):
                return
            began = time.monotonic()
            status, _ = self.ask("GET", f"/api/v1/search/suggest?q={quote(words[:end])}&lang={self.language}", **JSON)  # fmt: skip
            with self.crowd.seen.lock:
                self.crowd.seen.pages.append(
                    Page(
                        self.number,
                        "press: letters",
                        began - self.crowd.began,
                        time.monotonic() - began,
                        1,
                        {str(status): 1},
                    )
                )

    # -- somebody who orders ----------------------------------------------------------------------

    def orders_again_and_again(self) -> None:
        self.reads(0, 20)
        while not self.crowd.over.is_set():
            account = self.crowd.next_account()
            if account is None:
                return
            # By the names that a browser gets over HTTPS (D-197).
            self.cookies = {"__Host-session": account["session"], "__Host-csrf": account["csrf"]}
            self.csrf, self.language = account["csrf"], account["language"]
            self._orders_once(account["address"])
            if not self.reads(4, 12):
                return

    def _orders_once(self, address: str) -> None:
        lang, seed = self.language, self.crowd.seed
        scarce = self.chance.random() < 0.35
        goods = seed["products"][: seed["scarce"]] if scarce else seed["products"][seed["scarce"] :]
        good = self.chance.choice([one for one in goods if one["price"] < 9_000_000])
        self.page("product", f"/{lang}/p/{good['slug']}")
        if not self.reads(3, 8):
            return
        # Whoever ordered in the crowd before may have been stopped with goods of another shop in the cart.
        emptied, _ = self.ask("DELETE", "/api/v1/cart", {}, **JSON)
        if emptied >= 400:
            self.crowd.seen.troubles.append(f"the cart could not be emptied: {emptied}")
        pieces = 1 if scarce else self.chance.randint(1, 2)
        if not self._says_yes("cart", "PUT", f"/api/v1/cart/items/{good['offer']}", {"quantity": pieces}):  # fmt: skip
            return
        self.page("cart", f"/{lang}/cart", f"/api/v1/cart?lang={lang}")
        if not self.reads(3, 8):
            return
        self.page("checkout", f"/{lang}/checkout")
        choices = {
            "address_id": address,
            "deliveries": [{"store_slug": good["shop"], "method": "seller_rider"}],
        }
        quoted = self._says_yes("quote", "POST", "/api/v1/checkout/quote", choices)
        if quoted is None or not self.reads(2, 6):
            self.ask("DELETE", "/api/v1/cart", {}, **JSON)
            return
        body = {
            **choices, "payment_method": "cash", "idempotency_key": secrets.token_urlsafe(18),
            "expected_total_santim": quoted["grand_total_santim"],
        }  # fmt: skip
        # One in four has a bad line: the phone sends the order again, sometimes at once.
        times = 2 if self.chance.random() < 0.25 else 1
        jobs = [self.pool.submit(self._says_yes, "order", "POST", "/api/v1/checkout", body) for _ in range(times)]  # fmt: skip
        made = [job.result() for job in jobs]
        with self.crowd.seen.lock:
            self.crowd.seen.orders += [
                {
                    "id": one["id"], "code": one["code"], "total": one["grand_total_santim"],
                    "offer": good["offer"], "pieces": pieces, "price": good["price"],
                    "key": body["idempotency_key"],
                }
                for one in made if one is not None
            ]  # fmt: skip
        placed = next((one for one in made if one is not None), None)
        if placed is None:
            self.ask("DELETE", "/api/v1/cart", {}, **JSON)
        else:
            self.page("order", f"/{lang}/orders/{placed['id']}")

    def _says_yes(self, kind: str, method: str, path: str, body: Any) -> Any:
        """A press, timed like a page. None: MarkX said no, in words of its own."""
        began = time.monotonic()
        try:
            status, data = self.ask(method, path, body, **JSON)
        except Exception as trouble:
            with self.crowd.seen.lock:
                self.crowd.seen.troubles.append(f"{kind}: {type(trouble).__name__} {trouble}")
            return None
        with self.crowd.seen.lock:
            self.crowd.seen.pages.append(
                Page(
                    self.number,
                    f"press: {kind}",
                    began - self.crowd.began,
                    time.monotonic() - began,
                    1,
                    # A "no" in words is an answer as good as a yes; too much at once is none.
                    {str(status) if status < 400 or status in (401, 409, 429) or status >= 500 else "said no": 1},
                )
            )  # fmt: skip
            if status >= 400:
                try:
                    said = json.loads(data)["error"]
                    code = f"{said['code']} {said.get('details') or ''}".strip()
                except (ValueError, KeyError, TypeError):
                    code = data[:80].decode("utf-8", "replace")
                self.crowd.seen.refused.append(f"{kind}: {status} {code}")
        return json.loads(data) if status < 400 else None


class Crowd:
    def __init__(
        self, seed: dict[str, Any], connect: tuple[str, int], host: str, ca: str,
        pause: tuple[float, float], part: tuple[int, int] = (0, 1),
    ) -> None:  # fmt: skip
        self.pause, self.part = pause, part
        self.seed, self.connect, self.host = seed, connect, host
        self.tls = ssl.create_default_context(cafile=ca)
        self.seen = Seen()
        self.over = threading.Event()
        self.began = time.monotonic()
        self._accounts = list(seed["people"])[part[0] :: part[1]]
        self._lock = threading.Lock()

    def next_account(self) -> dict[str, str] | None:
        with self._lock:
            return self._accounts.pop() if self._accounts else None

    def comes(self, look: int, order: int, minutes: float, sources: Sequence[str]) -> None:
        self.began = time.monotonic()
        people = [
            Person(self, n, sources[n % len(sources)] if sources else None)
            for n in range(self.part[0], (look + order) * self.part[1], self.part[1])
        ]
        habits: list[Callable[[], None]] = [p.looks_around for p in people[:look]]
        habits += [p.orders_again_and_again for p in people[look:]]
        threads = [threading.Thread(target=habit, daemon=True) for habit in habits]
        for one in threads:
            one.start()
        self.over.wait(minutes * 60)
        self.over.set()
        for one in threads:
            one.join(60)
        assert not any(one.is_alive() for one in threads), "somebody still waits for an answer"


def summary(seen: Seen, minutes: float) -> dict[str, Any]:
    statuses: dict[str, int] = {}
    for page in seen.pages:
        for status, count in page.statuses.items():
            statuses[status] = statuses.get(status, 0) + count
    kinds = {}
    for kind in sorted({page.kind for page in seen.pages}):
        kinds[kind] = _times([page.seconds for page in seen.pages if page.kind == kind])
    return {
        "minutes": minutes,
        "pages": _times([page.seconds for page in seen.pages if not page.kind.startswith("press")]),
        "kinds": kinds, "statuses": statuses, "orders": len({one["id"] for one in seen.orders}),
        "requests_a_second": round(sum(statuses.values()) / (minutes * 60), 1),
        "refused": {one: seen.refused.count(one) for one in sorted(set(seen.refused))},
        "troubles": seen.troubles[:20],
    }  # fmt: skip


def _times(seconds: list[float]) -> dict[str, float]:
    if not seconds:
        return {"count": 0}
    ordered = sorted(seconds)

    def at(share: float) -> float:
        return round(ordered[min(len(ordered) - 1, int(len(ordered) * share))], 2)

    return {"count": len(ordered), "half": at(0.5), "95 of 100": at(0.95), "longest": at(1)}


def addresses(span: str | None) -> list[str]:
    if not span:
        return []
    first, last = span.split("-")
    head, low = first.rsplit(".", 1)
    return [f"{head}.{n}" for n in range(int(low), int(last.rsplit(".", 1)[1]) + 1)]


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("seed", "out", "connect", "host", "ca"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--look", type=int, default=50)
    parser.add_argument("--order", type=int, default=10)
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--from-addresses")
    # How long somebody who looks around stays on a page: between so many seconds and so many.
    parser.add_argument("--pause", type=float, nargs=2, default=(5, 15))
    # One of so many crowds that come at the same moment: a process of Python fills one processor.
    parser.add_argument("--part", type=int, nargs=2, default=(0, 1))
    chosen = parser.parse_args()
    host, port = chosen.connect.rsplit(":", 1)
    seed = json.loads(Path(chosen.seed).read_text(encoding="utf-8"))
    crowd = Crowd(
        seed, (host, int(port)), chosen.host, chosen.ca, tuple(chosen.pause), tuple(chosen.part)
    )
    crowd.comes(chosen.look, chosen.order, chosen.minutes, addresses(chosen.from_addresses))
    out = {
        "summary": summary(crowd.seen, chosen.minutes), "orders": crowd.seen.orders,
        "pages": [[one.kind, round(one.seconds, 3)] for one in crowd.seen.pages],
    }  # fmt: skip
    Path(chosen.out).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out["summary"], ensure_ascii=False, indent=1))  # noqa: T201


if __name__ == "__main__":
    main()
