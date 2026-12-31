from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Index, Integer, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, UUIDPrimaryKey, in_check

# How the weekly check calls a hole that a newer whole copy has mended: only the minutes before that
# copy are gone. It stands here because the worker's watch reads it, and needs nothing else of
# `minutes.py`.
MENDED = "before a newer whole copy"


class BackupMinutes(Base):
    """How the last minutes are kept away from this server (D-198): one row, written by the
    backup service, read by the worker's watch. The application's role may only read it."""

    __tablename__ = "backup_minutes"
    __table_args__ = (CheckConstraint("id = 1", name="one_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # Since when pieces are sent at all, and when the last one arrived there.
    began_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_piece: Mapped[str | None] = mapped_column(Text)
    # A piece is missing since then, and the whole copy that mends it is not taken yet.
    gap_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The newest whole copy, and its size there.
    base_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    base_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    # Sealed pieces that wait on this server, and everything that was sent since the beginning.
    waiting: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    waiting_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    sent_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    error_code: Mapped[str | None] = mapped_column(Text)
    # Why the last whole copy could not be taken; None: it was.
    base_error_code: Mapped[str | None] = mapped_column(Text)
    noted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


RUN_KINDS = ("backup", "drill", "verify")
RUN_STATUSES = ("running", "succeeded", "incomplete", "failed", "skipped", "abandoned")


class BackupRun(UUIDPrimaryKey, Base):
    """One attempt of the backup service, a restore drill or a verification
    (D-094). Written by the backup service (as the schema owner); the API's
    role may only read it, and the worker's watch turns it into alerts.

    `verified` means the set's every piece was read back from the destination
    and matched; `offsite` means that destination is away from this server.
    Only a run that is both, and `succeeded`, is a fresh off-server recovery
    point. Nothing here is a secret: the destination is named by provider,
    host, bucket and prefix only.
    """

    __tablename__ = "backup_runs"
    __table_args__ = (
        in_check("kind", RUN_KINDS),
        in_check("status", RUN_STATUSES),
        CheckConstraint(
            "(status = 'running') = (finished_at is null)", name="finished_unless_running"
        ),
        CheckConstraint(
            "status not in ('failed', 'abandoned') or error_code is not null",
            name="failure_has_a_code",
        ),
        CheckConstraint("not verified or status = 'succeeded'", name="verified_only_if_succeeded"),
        CheckConstraint(
            "finished_at is null or finished_at >= started_at", name="finished_after_start"
        ),
        Index("ix_backup_runs_kind_started", "kind", "started_at"),
    )

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="running")
    backup_id: Mapped[str | None] = mapped_column(Text)
    environment: Mapped[str] = mapped_column(Text, nullable=False)
    destination: Mapped[str] = mapped_column(Text, nullable=False)
    offsite: Mapped[bool] = mapped_column(Boolean, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    database_bytes: Mapped[int | None] = mapped_column(BigInteger)
    object_count: Mapped[int | None] = mapped_column(Integer)
    object_bytes: Mapped[int | None] = mapped_column(BigInteger)
    new_objects: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(Text)
    error_summary: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
