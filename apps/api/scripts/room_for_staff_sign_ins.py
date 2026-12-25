"""Room for the journeys' staff sign-ins, in their throwaway database only.

MarkX takes thirty staff sign-ins of one address in a quarter of an hour
(`tests/api/test_auth_staff.py` holds that). All the journeys sign in from one address, and
a fast run passes thirty: here the count of them stays at one. Every other limit counts on.

    uv run python -m scripts.room_for_staff_sign_ins
"""

from sqlalchemy import create_engine, text

from markx.core.config import get_config

config = get_config()
if config.is_real_environment:
    raise SystemExit("only for the throwaway database of the journeys")
with create_engine(config.migration_database_url).begin() as connection:
    connection.execute(
        text(
            "create or replace function journeys_stay_at_one() returns trigger "
            "language plpgsql as $$ begin new.count := 1; return new; end $$"
        )
    )
    connection.execute(
        text(
            "create or replace trigger journeys_stay_at_one before update on rate_limit_counters "
            "for each row when (new.bucket like 'staff-login:ip:%') "
            "execute function journeys_stay_at_one()"
        )
    )
