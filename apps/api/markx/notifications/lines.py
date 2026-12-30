"""What waits in the outbox waits in one of four lines (D-193).

Everything stood in one line, first come first served: when thousands of prices went off sale at
once, each of them asked for a new search entry, and a message to somebody who waited for it stood
behind all of them. Now messages to people go first, and each other line still gets its turn: after
every few messages the worker takes one from the others, one line after another (`worker.outbox`).

A row's line is written with it, so that the oldest of a line is found by an index.
"""

from __future__ import annotations

from typing import Final

# To one person, about something that has just happened: an order, a link, a code, an answer.
PEOPLE: Final = 0
# To people too, and the same to very many of them on one morning: nobody else's message waits for it.
MANY: Final = 1
# What people are not told of: pictures and stars.
WORK: Final = 2
SEARCH: Final = 3

LINES: Final = (PEOPLE, MANY, WORK, SEARCH)

_OF_TOPIC: Final = {
    "search.rebuild": SEARCH,
    "images.render": WORK,
    "images.copies": WORK,
    "reviews.recount": WORK,
    # A reminder of prices goes to every shop on the same morning.
    "email.price_reminder": MANY,
}
# The bills of a month go out together, and so do their reminders and the figures of a week.
_TO_MANY: Final = (
    "seller.weekly_report", "seller.prices_", "seller.rest_day", "bill.sent", "bill.covered", "bill.overdue",
    "bill.paused", "bill.unpaid_",
)  # fmt: skip


def of_topic(topic: str) -> int:
    return _OF_TOPIC.get(topic, PEOPLE)


def of_template(template: str) -> int:
    return MANY if template.startswith(_TO_MANY) else PEOPLE
