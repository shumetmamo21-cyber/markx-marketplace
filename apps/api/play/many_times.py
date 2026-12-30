"""How long pages and jobs take on the copy that `play.many` made (D-193).

    uv run python -m play.many_times              each page's question to the API, five times
    uv run python -m play.many_times --exports    and a whole year of the bookkeeper's files
    uv run python -m play.many_times --jobs       the night's search, the week, the bills

Each line has the time of the best of five and what the answer was, in short: the same letters before
and after a change mean the same answer. It only reads, but for `--jobs`, which does what a night does.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from play import many

SHOWN = 160  # letters of a slow statement
STAFF = "+251900000001"


def _say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _staff() -> Any:
    """Somebody of the staff who may see everything, and their browser."""
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from markx import registry  # noqa: F401
    from markx.accounts import service as accounts
    from markx.accounts.models import SessionKind, SignInMethod, StaffMember, StaffRole, User
    from markx.core.db import session_scope
    from markx.main import app

    with session_scope() as db:
        user = db.scalar(select(User).where(User.phone == STAFF))
        if user is None:
            user = User(phone=STAFF, name="Made up", language="en")
            db.add(user)
            db.flush()
            db.add(
                StaffMember(
                    user_id=user.id,
                    role=StaffRole.SUPER_ADMIN,
                    is_active=True,
                    password_hash="nobody signs in with it",  # noqa: S106
                )
            )
            db.flush()
        token = accounts.start_session(
            db, user, kind=SessionKind.STAFF, transport="cookie", ip=None, user_agent=None,
            method=SignInMethod.TELEGRAM,
        )  # fmt: skip
    browser = TestClient(app, headers={"X-MarkX-Client": "web"})
    browser.cookies.set("markx_session", token)
    return browser


def _short(content: bytes) -> str:
    """The answer in six letters, without what differs by the moment alone."""
    try:
        body = json.dumps(json.loads(content), sort_keys=True).encode()
    except ValueError:
        body = content
    return hashlib.sha256(body).hexdigest()[:6]


def _statements() -> list[tuple[float, str]]:
    """From now on, how long each statement takes."""
    from sqlalchemy import event

    from markx.core.db import get_engine

    said: list[tuple[float, str]] = []

    @event.listens_for(get_engine(), "before_cursor_execute")
    def _begins(conn: Any, *_: Any) -> None:
        conn.info["began"] = time.perf_counter()

    @event.listens_for(get_engine(), "after_cursor_execute")
    def _ends(conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        said.append((time.perf_counter() - conn.info["began"], " ".join(statement.split())))

    return said


def pages(only: str, why: bool, exports: bool) -> None:
    from sqlalchemy import text

    from markx.core.db import session_scope

    staff = _staff()
    with session_scope() as db:
        store, _ = db.execute(
            text(
                "select s.slug, s.seller_id from stores s join offers o using (seller_id)"
                " group by 1, 2 order by count(*) desc limit 1"
            )
        ).one()
    today = datetime.now(UTC).date()
    year = {"first_day": str(today - timedelta(days=364)), "last_day": str(today)}
    asked: list[tuple[str, str, dict[str, Any]]] = [
        ("the staff's first page", "/admin/today", {}),
        ("the dashboard", "/admin/dashboard", {"days": 30}),
        ("before real customers", "/admin/before-customers", {}),
        ("orders: who needs somebody", "/admin/orders", {"show": "needs"}),
        ("orders: all", "/admin/orders", {"show": "all"}),
        ("the bills", "/admin/bills", {}),
        ("the problems", "/admin/orders/problems", {}),
        ("requests about data", "/admin/data-requests", {}),
        ("shops to call", "/admin/offers/shops-to-call", {}),
        ("search: phone", "/search", {"q": "phone"}),
        ("search: ስልክ", "/search", {"q": "ስልክ", "lang": "am"}),
        ("search: samsung galaxy", "/search", {"q": "samsung galaxy"}),
        ("search: nothing typed", "/search", {"q": ""}),
        ("the home page", "/search/home", {}),
        ("the largest shop's page", f"/catalog/stores/{store}/offers", {"limit": 500}),
        ("inside the largest shop: phone", "/search", {"q": "phone", "store": store}),
        ("the list for search engines", "/catalog/public-pages", {}),
        *((f"a year of {kind}", f"/admin/exports/{kind}", year)
          for kind in ("fees", "ledger", "seller-orders", "bill-payments", "seller-balances")),
    ]  # fmt: skip
    said = _statements() if why else []
    if not exports:
        asked = [one for one in asked if "/exports/" not in one[1]]
    for name, path, params in asked:
        if only and only not in name:
            continue
        took = []
        for _ in range(1 if why else 5):
            said.clear()
            began = time.perf_counter()
            answer = staff.get(f"/api/v1{path}", params=params)
            took.append(time.perf_counter() - began)
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
        _say(
            f"{min(took):7.3f} s  {answer.status_code}  {_short(answer.content)}"
            f"  {len(answer.content):>11,}  {name}  (most memory until now {peak} MB)"
        )
        for seconds, statement in sorted(said, reverse=True)[:6]:
            if seconds > 0.03:
                _say(f"           {seconds:.3f} s  {statement[:SHOWN]}")


def _timed(name: str, what: Callable[[], Any]) -> None:
    began = time.perf_counter()
    did = what()
    _say(f"{time.perf_counter() - began:7.2f} s  {did}  {name}")


def jobs() -> None:
    from markx import registry  # noqa: F401
    from markx.worker import jobs as scheduled

    by_name = {job.name: job for job in scheduled.JOBS}
    now = datetime.now(UTC)
    monday = now + timedelta(days=(7 - now.weekday()) % 7 or 7)
    morning = monday.replace(hour=6, minute=0)

    def run(name: str, moment: datetime) -> Callable[[], str]:
        def pieces() -> str:
            many_, times, longest = 0, 0, 0.0
            while True:
                began = time.perf_counter()
                did = scheduled.run_due_jobs(moment, [by_name[name]])
                one = did[0] if did else None
                longest = max(longest, time.perf_counter() - began)
                if one is None:
                    break
                many_, times = many_ + (one.result or 0), times + 1
                if not getattr(one, "more", False) or time.perf_counter() - began0 > 60:
                    break
            return f"{many_} in {times} pieces, the longest {longest:.2f} s"

        began0 = time.perf_counter()
        return pieces

    _timed("the figures of the week", run("sellers.weekly_report", morning))
    _timed("the drafts of the bills", run("billing.prepare_monthly", now))
    _timed(
        "the search at night, one minute of it",
        run("search.rebuild_all", now + timedelta(days=1)),
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m play.many_times", description=__doc__)
    parser.add_argument("--jobs", action="store_true")
    parser.add_argument("--why", action="store_true", help="and the slowest statements of each")
    parser.add_argument("--exports", action="store_true", help="and a year of each export")
    parser.add_argument("--only", default="", help="pages with this in their name")
    chosen = parser.parse_args()
    _say(f"on {many.NAME}")
    if chosen.jobs:
        jobs()
    else:
        pages(chosen.only, chosen.why, chosen.exports)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
