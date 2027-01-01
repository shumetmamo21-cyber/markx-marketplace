"""The evening on which a shop shows its goods to its customers (D-208), on the rehearsal of the production
stack: people come one after another, so many in an hour, and go again.

Each of them opens the link of a product, as it stands in the shop's channel, looks at the shop and at one
to three other products, and reads each page for a while. Three in twenty make an account, one in ten
orders without one, and four in ten of those want the same product. Three in ten of all come from one
address, the others from nine. Nobody has been there before: each fetches the site's own files too.

    python3 evening.py --an-hour 600 --minutes 4 (and --seed, --out, --connect, --host, --ca as visit.py)
"""

from __future__ import annotations

import argparse
import json
import random
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from play.crowd.visit import JSON, Crowd, Person, Wire, addresses, summary

NEW_ACCOUNTS, ORDERS, THE_SAME, AT_ONE_ADDRESS = 0.15, 0.10, 0.40, 0.30
READS = (8.0, 25.0)


class _Keeps(Wire):
    """A connection of a browser that keeps its cookies."""

    jar: dict[str, str]

    def ask(self, method: str, path: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:  # fmt: skip
        answer = super().ask(method, path, headers, body)
        for one in self.set_cookies:
            name, _, value = one.split(";", 1)[0].partition("=")
            self.jar[name] = value
        return answer


class Visitor(Person):
    def __init__(self, crowd: Crowd, number: int, source: str | None, area: str) -> None:
        super().__init__(crowd, number, source)
        self.area = area
        for one in self.wires:
            one.__class__ = _Keeps
            one.jar = self.cookies  # type: ignore[attr-defined]

    def comes_and_goes(self) -> None:
        lang, goods, chance = self.language, self.crowd.seed["products"], self.chance
        scarce = self.crowd.seed["scarce"]
        cheap = [one for one in goods[scarce + 1 :] if one["price"] < 4_500_000]
        good = goods[scarce] if chance.random() < THE_SAME else chance.choice(cheap)
        self.page("product", f"/{lang}/p/{good['slug']}")
        if not self.reads(*READS):
            return
        self.page("shop", f"/{lang}/s/{good['shop']}")
        for _ in range(chance.randint(1, 3)):
            if not self.reads(*READS):
                return
            self.page("product", f"/{lang}/p/{chance.choice(cheap)['slug']}")
        if not self.reads(*READS):
            return
        if chance.random() < NEW_ACCOUNTS:
            self._makes_an_account()
        elif chance.random() < ORDERS / (1 - NEW_ACCOUNTS):
            self._orders_as_a_guest(good)

    def _makes_an_account(self) -> None:
        self.page("sign-in", f"/{self.language}/register")
        if self.reads(10, 25):
            body = {
                "name": "Somebody", "email": f"{secrets.token_hex(8)}@example.com",
                "password": secrets.token_urlsafe(12), "language": self.language,
            }  # fmt: skip
            self._says_yes("account", "POST", "/api/v1/auth/email/register", body)
            self.page("account", f"/{self.language}/account")

    def _orders_as_a_guest(self, good: dict[str, Any]) -> None:
        lang = self.language
        if not self._says_yes("cart", "PUT", f"/api/v1/cart/items/{good['offer']}", {"quantity": 1}):  # fmt: skip
            return
        self.page("cart", f"/{lang}/cart", f"/api/v1/cart?lang={lang}")
        if not self.reads(3, 8):
            return
        self.page("checkout", f"/{lang}/checkout/guest", f"/api/v1/cart?lang={lang}")
        if not self.reads(20, 40):
            return
        body = {
            "guest": {
                "recipient_name": "Somebody", "phone": f"09{secrets.randbelow(10**8):08}",
                "delivery_area_id": self.area, "landmark": "The green gate",
            },
            "deliveries": [{"store_slug": good["shop"], "method": "seller_rider"}],
        }  # fmt: skip
        quoted = self._says_yes("quote", "POST", "/api/v1/checkout/guest/quote", body)
        if quoted is None or not self.reads(3, 8):
            return
        placed = self._says_yes(
            "order", "POST", "/api/v1/checkout/guest",
            {
                **body, "payment_method": "cash", "idempotency_key": secrets.token_urlsafe(18),
                "expected_total_santim": quoted["grand_total_santim"],
            },
        )  # fmt: skip
        if placed is not None:
            with self.crowd.seen.lock:
                self.crowd.seen.orders.append({"id": placed["order_code"]})
            self.page("order", f"/{lang}/track/{placed['tracking_path'].split('/track/')[1]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("seed", "out", "connect", "host", "ca", "from-addresses"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--an-hour", type=float, required=True)
    parser.add_argument("--minutes", type=float, default=4)
    parser.add_argument("--part", type=int, nargs=2, default=(0, 1))
    chosen = parser.parse_args()
    host, port = chosen.connect.rsplit(":", 1)
    seed = json.loads(Path(chosen.seed).read_text(encoding="utf-8"))
    part, parts = chosen.part
    crowd = Crowd(seed, (host, int(port)), chosen.host, chosen.ca, READS, (part, parts))
    sources = addresses(chosen.from_addresses)[:10]
    looks = Person(crowd, 0, sources[0])
    zones = json.loads(looks.ask("GET", "/api/v1/delivery/zones", **JSON)[1])
    area = next(a["id"] for z in zones if z["areas"] for a in z["areas"])
    chance = random.Random(208 + part)  # noqa: S311 (a play, not a secret)
    ends, number, there = time.monotonic() + chosen.minutes * 60, part, []
    most = 0
    while time.monotonic() < ends:
        source = sources[0] if chance.random() < AT_ONE_ADDRESS else chance.choice(sources[1:])
        visitor = Visitor(crowd, number, source, area)
        there.append(threading.Thread(target=visitor.comes_and_goes, daemon=True))
        there[-1].start()
        number += parts
        most = max(most, sum(one.is_alive() for one in there))
        crowd.over.wait(chance.expovariate(chosen.an_hour / parts / 3600))
    crowd.over.set()
    for one in there:
        one.join(90)
    out = {
        "summary": summary(crowd.seen, chosen.minutes) | {"came": len(there), "most_at_once": most},
        "orders": [], "pages": [[one.kind, round(one.seconds, 3)] for one in crowd.seen.pages],
        "began": [[round(one.began), round(one.seconds, 3)] for one in crowd.seen.pages],
    }  # fmt: skip
    Path(chosen.out).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
