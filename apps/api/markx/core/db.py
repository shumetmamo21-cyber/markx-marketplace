"""Database engine, session factory and the declarative base.

PostgreSQL is the referee (blueprint F.0): constraints carry stable names so
the application can tell which rule a rejected write broke.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache

from sqlalchemy import CheckConstraint, DateTime, Engine, MetaData, create_engine, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import NullPool

from markx.core.config import get_config
from markx.core.ids import uuid7

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def in_check(column: str, values: Iterable[str], name: str | None = None) -> CheckConstraint:
    """A CHECK that a text column holds one of the allowed values (blueprint G.8 rule 7)."""
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} in ({allowed})", name=name or f"{column}_allowed")


class UUIDPrimaryKey:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)


class CreatedAt:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Timestamps(CreatedAt):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


_OPTIONS = "-c timezone=UTC -c statement_timeout=15000 -c jit=off"


def _engine(pool_size: int, max_overflow: int) -> Engine:
    return create_engine(
        get_config().database_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        # A database error leaves out the parameters of its query: they may be
        # someone's address, number or name (D-122). What PostgreSQL itself
        # says about a value it refuses is still in it.
        hide_parameters=True,
        # PostgreSQL never compiles a query first (`jit`): MarkX asks for a few rows at a time, and
        # compiling one took ten times as long as answering it, whenever the database took it for a
        # dear one (D-182).
        connect_args={"options": _OPTIONS},
    )


class _MadeOnce:
    """One engine for the whole process, whoever asks first. `lru_cache` alone lets several threads that
    ask in the same first moment each make one, with connections of its own that nobody counted (D-199)."""

    def __init__(self, make: Callable[[], Engine]) -> None:
        self._make = make
        self._made: Engine | None = None
        self._making = threading.Lock()

    def __call__(self) -> Engine:
        with self._making:
            if self._made is None:
                self._made = self._make()
            return self._made

    def cache_clear(self) -> None:
        with self._making:
            self._made = None


@_MadeOnce
def get_engine() -> Engine:
    config = get_config()
    return _engine(config.db_pool_size, config.db_max_overflow)


# So many connections are for what a request writes down beside its own work.
_BESIDE = 5


@_MadeOnce
def get_side_engine() -> Engine:
    """A few connections for what is counted in a transaction of its own while a request has one
    already (`ratelimit`), apart from those of the requests (D-170). Whoever has one of these asks
    for no other, so it is soon free."""
    return _engine(_BESIDE, _BESIDE)


@contextmanager
def read_as_of_now() -> Iterator[Session]:
    """For reading something long while somebody downloads it (D-193): all of it as it stands at this
    moment, by a connection of its own, which no request waits for. It writes nothing, and ends when nobody
    has taken more of it for ten minutes."""
    engine = create_engine(
        get_config().database_url, poolclass=NullPool, hide_parameters=True,
        isolation_level="REPEATABLE READ",
        connect_args={"options": f"{_OPTIONS} -c default_transaction_read_only=on"
                      " -c idle_in_transaction_session_timeout=600000"},
    )  # fmt: skip
    session = Session(engine, autoflush=False)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)


def let_go(db: Session) -> None:
    """Before something slow that needs no database: the request's connection goes back meanwhile,
    and the next question gets one again (D-190). Only where nothing is written yet, nor locked: a
    refusal afterwards could not undo it."""
    if db.new or db.dirty or db.deleted:
        raise RuntimeError("something is written already")
    db.commit()


@contextmanager
def session_scope() -> Iterator[Session]:
    """One unit of work: commit on success, roll back on any error."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
