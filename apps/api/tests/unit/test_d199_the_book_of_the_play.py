"""The book of the played market and MarkX count from one pass of the worker to another, each with a clock
that it reads for itself. Whatever some thousandths of a second say, a day later is a day later."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from play.book import BUYER_IS_ASKED_AGAIN, BUYER_IS_SILENT, Book

ASKED = datetime(2027, 5, 1, 7, 0, 0, 3000, tzinfo=UTC)


@pytest.mark.parametrize(
    ("later", "over"),
    [(timedelta(milliseconds=-2), True), (timedelta(milliseconds=2), True), (timedelta(minutes=-10), False)],
)  # fmt: skip
def test_who_says_nothing_is_silent_in_the_pass_that_comes_a_day_later(
    later: timedelta, over: bool
) -> None:
    ended: list[str] = []
    book = cast("Any", SimpleNamespace(problem_ends=lambda _part, by: ended.append(by)))
    problem = SimpleNamespace(
        stage="check", way="another_piece", since=ASKED - BUYER_IS_ASKED_AGAIN, asked_again=ASKED
    )
    part = cast("Any", SimpleNamespace(problem=problem, travels=timedelta(0)))
    now = ASKED + (BUYER_IS_SILENT - BUYER_IS_ASKED_AGAIN) + later
    Book._problem_goes_on(book, part, now)
    assert ended == (["system"] if over else [])
