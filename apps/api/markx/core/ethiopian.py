"""The Ethiopian calendar (blueprint C-05, I.7; D-106).

The website shows dates in Amharic in the Ethiopian calendar with the
Gregorian date in brackets (`apps/web/src/lib/ethiopian.ts`, the same
arithmetic). The API needs it where it writes a date into words itself: the
weekly Telegram message (S-26) names the week it covers.

Pure arithmetic on whole days. The tests check it against fixed dates taken
from the calendar data in ICU and against the calendar's own rules for every
day from 1900 to 2100. The month names are those of the same data (CLDR).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

# Meskerem 1 of year 0 (Amete Mihret) as a proleptic Gregorian ordinal: with
# it, the last year of every four-year cycle is the leap year (year % 4 == 3).
_EPOCH = date(7, 8, 28).toordinal()

MONTHS_AM = (
    "መስከረም", "ጥቅምት", "ኅዳር", "ታኅሣሥ", "ጥር", "የካቲት", "መጋቢት",
    "ሚያዝያ", "ግንቦት", "ሰኔ", "ሐምሌ", "ነሐሴ", "ጳጉሜን",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class EthiopianDate:
    year: int
    month: int  # 1 to 13; the 13th, Pagume, has 5 days, 6 in a leap year
    day: int


def to_ethiopian(day: date) -> EthiopianDate:
    days = day.toordinal() - _EPOCH
    cycle, in_cycle = divmod(days, 1461)
    year_in_cycle = in_cycle // 365 - in_cycle // 1460
    day_of_year = in_cycle % 365 + 365 * (in_cycle // 1460)
    return EthiopianDate(4 * cycle + year_in_cycle, day_of_year // 30 + 1, day_of_year % 30 + 1)


def amharic_date(day: date) -> str:
    """The day, the month's name and the year: "7 ኅዳር 2019"."""
    found = to_ethiopian(day)
    return f"{found.day} {MONTHS_AM[found.month - 1]} {found.year}"


# The parts of the day and the hour each begins at, as the website writes them
# (`apps/web/src/lib/ethiopian.ts`).
DAY_PARTS = ((0, "በሌሊት"), (6, "ጥዋት"), (12, "ከሰዓት"), (18, "በምሽት"))
WEEKDAYS_AM = ("ሰኞ", "ማክሰኞ", "ረቡዕ", "ሐሙስ", "ዓርብ", "ቅዳሜ", "እሁድ")


def amharic_clock(hour: int, minute: int) -> str:
    """The Ethiopian clock: "ጥዋት 2:30" for half past eight in the morning."""
    words = next(words for begins, words in reversed(DAY_PARTS) if hour >= begins)
    return f"{words} {(hour + 6) % 12 or 12}:{minute:02}"


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip
_ADDIS_ABABA = timezone(timedelta(hours=3))
# The months of the Gregorian date as the pages shorten them (`formatDate` in
# `apps/web/src/lib/format.ts`, which asks the browser's own calendar data; a test there and one
# here hold the two together).
GREGORIAN_AM = (
    "ጃን", "ፌብ", "ማርች", "ኤፕሪ", "ሜይ", "ጁን", "ጁላይ", "ኦገስ", "ሴፕቴ", "ኦክቶ", "ኖቬም", "ዲሴም",
)  # fmt: skip
_GREGORIAN_EN = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sept", "Oct", "Nov", "Dec",
)  # fmt: skip


def date_in_words(day: date, language: str) -> str:
    """A day with its year, as the pages write it: "16 Nov 2026", and in Amharic the Ethiopian date
    first, "7 ኅዳር 2019 (16 ኖቬም 2026)"."""
    if language == "en":
        return f"{day.day} {_GREGORIAN_EN[day.month - 1]} {day.year}"
    return f"{amharic_date(day)} ({day.day} {GREGORIAN_AM[day.month - 1]} {day.year})"


def day_in_words(day: date, language: str) -> str:
    """With its weekday, for a message that somebody may read later: "Monday, 28 December",
    "ሰኞ፣ 19 ታኅሣሥ (28/12)"."""
    if language == "en":
        return f"{_WEEKDAYS[day.weekday()]}, {day.day} {_MONTHS[day.month - 1]}"
    found = to_ethiopian(day)
    month = MONTHS_AM[found.month - 1]
    return f"{WEEKDAYS_AM[day.weekday()]}፣ {found.day} {month} ({day.day}/{day.month})"


def moment_in_words(moment: datetime, language: str) -> str:
    """The day and the time in Addis Ababa: "Monday, 28 December at 8:30", and in Amharic on the
    Ethiopian clock."""
    local = moment.astimezone(_ADDIS_ABABA)
    if local.hour == local.minute == 0:  # when a day begins, only the day is said
        return day_in_words(local.date(), language)
    if language == "en":
        return f"{day_in_words(local.date(), language)} at {local.hour}:{local.minute:02}"
    return f"{day_in_words(local.date(), language)} {amharic_clock(local.hour, local.minute)}"
