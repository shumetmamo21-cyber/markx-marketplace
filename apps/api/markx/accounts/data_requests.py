"""People who ask MarkX to see, correct or delete their data (requirement
C-28; D-134, the audit's L4).

The person asks on their account page. Staff find the request in a list, write
an answer, and the person reads it on the same page; more than one answer may
be written. Then staff close the request: done, or refused with the reason in
the answer. A request is closed only once it was answered.

**Nothing is exported, corrected or deleted by this.** What an answer promises,
somebody does by hand (docs/runbooks/checklists.md, "A request about somebody's
data"). Who opened a request is written in the audit log, never what it says.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.accounts.models import DataRequest, DataRequestAnswer, User
from markx.audit.service import Actor, record_by, record_view
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound
from markx.notifications import service as notifications
from markx.trust.conflict import refuse_conflict

# PROVISIONAL (P-134-7, D-134): how many requests one person may have open.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
OPEN_AT_MOST = 3
OPEN, DONE, REFUSED = "open", "done", "refused"


def _now() -> datetime:
    return datetime.now(UTC)


def _answers(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    found: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for answer in db.scalars(
        select(DataRequestAnswer)
        .where(DataRequestAnswer.request_id.in_(ids))
        .order_by(DataRequestAnswer.created_at, DataRequestAnswer.id)
    ):
        found.setdefault(answer.request_id, []).append(
            {"body": answer.body, "created_at": answer.created_at}
        )
    return found


def _out(request: DataRequest, answers: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": request.id,
        "kind": request.kind,
        "note": request.note,
        "status": request.status,
        "created_at": request.created_at,
        "resolved_at": request.resolved_at,
        "answers": answers,
    }


# -- the person -------------------------------------------------------------------------------


def of_person(db: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    requests = list(
        db.scalars(
            select(DataRequest)
            .where(DataRequest.user_id == user_id)
            .order_by(DataRequest.created_at.desc())
        )
    )
    answers = _answers(db, [request.id for request in requests])
    return [_out(request, answers.get(request.id, [])) for request in requests]


def ask(db: Session, user: User, *, kind: str, note: str | None) -> dict[str, Any]:
    # One at a time for a person, so the count is right.
    db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    waiting = db.scalar(
        select(func.count())
        .select_from(DataRequest)
        .where(DataRequest.user_id == user.id, DataRequest.status == OPEN)
    )
    if int(waiting or 0) >= OPEN_AT_MOST:
        raise Conflict(
            "data_requests_waiting",
            f"{BRAND} has your earlier requests and has not answered them yet. Please wait for them.",
        )
    request = DataRequest(user_id=user.id, kind=kind, note=(note or "").strip() or None)
    db.add(request)
    db.flush()
    db.refresh(request)
    return _out(request, [])


# -- staff ------------------------------------------------------------------------------------


def _staff_out(request: DataRequest, user: User, answers: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        **_out(request, answers),
        # Who asks, so that staff can reach them and find what is theirs.
        "user_id": user.id,
        "name": user.name,
        "phone": user.phone,
        "email": user.email,
        "email_confirmed": user.email_confirmed_at is not None,
    }


def for_staff(db: Session, actor: Actor, *, is_open: bool, limit: int) -> list[dict[str, Any]]:
    """The open requests, the oldest first; or the closed ones, the newest first."""
    query = select(DataRequest, User).join(User, User.id == DataRequest.user_id).limit(limit)
    if is_open:
        query = query.where(DataRequest.status == OPEN).order_by(DataRequest.created_at)
    else:
        query = query.where(DataRequest.status != OPEN).order_by(DataRequest.resolved_at.desc())
    rows = db.execute(query).all()
    answers = _answers(db, [request.id for request, _ in rows])
    for request, _ in rows:
        record_view(db, actor, "data_request", request.id)
    return [_staff_out(request, user, answers.get(request.id, [])) for request, user in rows]


def waiting(db: Session) -> int:
    return int(
        db.scalar(select(func.count()).select_from(DataRequest).where(DataRequest.status == OPEN))
        or 0
    )


def _open_request(db: Session, actor: Actor, request_id: uuid.UUID, action: str) -> DataRequest:
    request = db.scalar(select(DataRequest).where(DataRequest.id == request_id).with_for_update())
    if request is None:
        raise NotFound("data_request_not_found", "That request was not found.")
    # Nobody answers their own (D-098).
    refuse_conflict(
        db, actor, action=action, target_type="data_request", target_id=request.id,
        account_user_id=request.user_id,
    )  # fmt: skip
    if request.status != OPEN:
        raise Conflict("data_request_closed", "This request is closed already.")
    return request


def _one(db: Session, request: DataRequest) -> dict[str, Any]:
    user = db.get(User, request.user_id)
    assert user is not None
    return _staff_out(request, user, _answers(db, [request.id]).get(request.id, []))


def answer(
    db: Session, actor: Actor, request_id: uuid.UUID, *, body: str, idempotency_key: str | None
) -> dict[str, Any]:
    """Staff write to the person, who is told and reads it on the account page.
    The same `idempotency_key` is the same answer (D-128)."""
    assert actor.user_id is not None
    if idempotency_key is not None:
        arrived = db.scalar(
            select(DataRequest)
            .join(DataRequestAnswer, DataRequestAnswer.request_id == DataRequest.id)
            .where(
                DataRequest.id == request_id,
                DataRequestAnswer.idempotency_key == idempotency_key,
            )
        )
        if arrived is not None:
            return _one(db, arrived)
    request = _open_request(db, actor, request_id, "data_request.answer")
    if idempotency_key is not None and db.scalar(
        select(DataRequestAnswer.id).where(
            DataRequestAnswer.request_id == request.id,
            DataRequestAnswer.idempotency_key == idempotency_key,
        )
    ):
        return _one(db, request)  # the same answer arrived while this one waited
    db.add(
        DataRequestAnswer(
            request_id=request.id, body=body, idempotency_key=idempotency_key,
            answered_by_user_id=actor.user_id,
        )
    )  # fmt: skip
    db.flush()
    record_by(db, actor, "data_request.answer", "data_request", request.id)
    notifications.notify(
        db, request.user_id, "account.data_request_answered", {"request_id": str(request.id)}
    )
    return _one(db, request)


def close(db: Session, actor: Actor, request_id: uuid.UUID, *, refused: bool) -> dict[str, Any]:
    request = _open_request(db, actor, request_id, "data_request.close")
    if not _answers(db, [request.id]):
        raise Conflict("data_request_unanswered", "Write an answer first: the person reads it.")
    request.status = REFUSED if refused else DONE
    request.resolved_at = _now()
    db.flush()
    record_by(
        db, actor, "data_request.close", "data_request", request.id,
        before={"status": OPEN}, after={"status": request.status},
    )  # fmt: skip
    return _one(db, request)
