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
FIELD_OF: Final[dict[str, str]] = {
    "phone_invalid": "phone",
    "email_invalid": "email",
    "name_required": "name",
    "password_too_short": "password",
    "password_too_long": "password",
    "password_too_easy": "password",
    "account_password_required": "password",
    "current_password_required": "current_password",
    "telegram_code_six_digits": "code",
    "title_required": "title",
    "description_required": "description",
    "restricted_goods": "title",
    "price_invalid": "price",
    "stock_invalid": "quantity",
    "stock_or_made_to_order": "quantity",
    "made_to_order_days_invalid": "made_to_order_days",
    "digital_link_invalid": "digital_link",
    "choices_word_missing": "name",
    "category_inactive": "category_id",
    "tin_invalid": "tin",
    "tin_required": "tin",
    "store_name_invalid": "name",
    "store_name_ours": "name",
    "store_slug_invalid": "slug",
    "payment_name_invalid": "account_name",
    "telebirr_number_invalid": "account_number",
    "account_number_invalid": "account_number",
    "bill_payment_amount": "amount",
    "bill_payment_day": "paid_on",
    "payment_reference_invalid": "reference",
    "place_name_required": "place_name",
    "town_unknown": "town_id",
    "question_leads_elsewhere": "question",
    "request_words_personal": "words",
    "courier_phone_invalid": "courier_phone",
    "arrives_on_invalid": "arrives_on",
    "ready_by_invalid": "ready_by",
    "ready_by_required": "ready_by",
    "reason_required": "reason",
    "away_day_out_of_range": "back_on",
    "digital_key_required": "digital_key",
    "buyer_note_too_long": "note",
    "buyer_note_required": "note",
    "problem_amount": "amount_santim",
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
    return {**details, "fields": [{"field": field, "kind": "said"}]}
