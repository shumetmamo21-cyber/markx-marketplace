"""Which field of a form a refusal is about (D-211).

The first person who used MarkX on a real phone wrote a second telephone number that was too short, and
read "Check the fields and try again" three times, without a word of which field. So every refusal of what
somebody typed names its field and what is wrong with it: `details.fields`, each with `field` (the path in
the request) and `kind`. The page has the words for each kind in both languages, puts them at the field and
goes there (`apps/web/src/lib/at-the-field.ts`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

# What Pydantic calls it, and how the page says it. `n`: the number that belongs to it.
_KINDS: Final[dict[str, tuple[str, str | None]]] = {
    "missing": ("missing", None),
    "string_type": ("missing", None),
    "string_too_short": ("too_short", "min_length"),
    "string_too_long": ("too_long", "max_length"),
    "too_short": ("missing", None),
    "too_long": ("too_many", "max_length"),
    "greater_than_equal": ("at_least", "ge"),
    "greater_than": ("more_than", "gt"),
    "less_than_equal": ("at_most", "le"),
    "less_than": ("at_most", "lt"),
    "int_parsing": ("number", None),
    "int_type": ("number", None),
    "int_from_float": ("number", None),
    "float_parsing": ("number", None),
    "decimal_parsing": ("number", None),
    "literal_error": ("choose", None),
    "enum": ("choose", None),
    "uuid_parsing": ("choose", None),
    "uuid_type": ("choose", None),
    "date_from_datetime_parsing": ("day", None),
    "date_parsing": ("day", None),
    "date_type": ("day", None),
    "time_parsing": ("choose", None),
}

# A refusal by a service has words of its own; this is the field that it is about, as the request names it.
# One line for a field: its name, and the refusals that are about it. "-": only the service knows which of
# several fields it is, and says it (`details["field"]`); where it does not, no field is named.
_BY_FIELD: Final = """
phone: phone_invalid
email: email_invalid
name: name_required store_name_invalid store_name_ours
password: password_too_short password_too_long password_too_easy account_password_required
current_password: current_password_required
code: telegram_code_six_digits
title: title_required
description: description_required
price: price_invalid
quantity: stock_invalid stock_or_made_to_order
made_to_order_days: made_to_order_days_invalid
differs_in: choices_word_missing
choices: choices_missing choices_too_many choice_twice choice_word_invalid
week: hours_end_before_begin hours_break_half hours_break_outside
-: restricted_goods delivery_fee_too_high
digital_link: digital_link_invalid
category_id: category_inactive
tin: tin_invalid tin_required
slug: store_slug_invalid
account_name: payment_name_invalid
account_number: telebirr_number_invalid account_number_invalid
amount: bill_payment_amount
paid_on: bill_payment_day
reference: payment_reference_invalid
place_name: place_name_required
town_id: town_unknown
question: question_leads_elsewhere
words: request_words_personal
courier_phone: courier_phone_invalid
arrives_on: arrives_on_invalid
ready_by: ready_by_invalid ready_by_required
reason: reason_required
back_on: away_day_out_of_range
digital_key: digital_key_required
note: buyer_note_too_long buyer_note_required
amount_santim: problem_amount
"""
FIELD_OF: Final[dict[str, str]] = {
    code: field
    for field, _, codes in (line.partition(":") for line in _BY_FIELD.split("\n"))
    for code in codes.split()
    if field != "-"
}


def of_the_request(errors: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Field paths and what is wrong; what was sent is never echoed back."""
    return [
        {
            "field": ".".join(str(part) for part in error["loc"][1:]),
            "problem": error["msg"],
            **_kind(error),
        }
        for error in errors
    ]


def _kind(error: Mapping[str, Any]) -> dict[str, Any]:
    kind, number = _KINDS.get(str(error["type"]), ("other", None))
    found: dict[str, Any] = {"kind": kind}
    value = (error.get("ctx") or {}).get(number) if number else None
    if isinstance(value, int | float):
        # At least one letter: it is empty.
        if kind == "too_short" and value <= 1:
            return {"kind": "missing"}
        found["n"] = value
    return found


def of_a_service(code: str, details: Mapping[str, Any]) -> dict[str, Any]:
    """The same for the words of a service. `details["field"]` says it where one code is said of several
    fields, such as a second telephone number."""
    field = details.get("field") or FIELD_OF.get(code)
    if field is None or "fields" in details:
        return dict(details)
    said = {name: value for name, value in details.items() if name != "field"}
    return {**said, "fields": [{"field": field, "kind": "said"}]}
