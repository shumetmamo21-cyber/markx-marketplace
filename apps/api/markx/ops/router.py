"""Operations routes (blueprint F.12, D.18; D-064).

`/healthz/worker`       for an outside uptime monitor: is the worker running?
`/admin/ops/status`     for staff: open alerts, the scheduled jobs, the outbox
`/admin/ops/alerts`     for staff: recent alerts, open and resolved
"""

from __future__ import annotations

import html
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, select

from markx.accounts.deps import Principal, require_staff
from markx.accounts.permissions import StaffCapability
from markx.core import ratelimit, settings_store
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.errors import NotFound, error_body
from markx.core.http import Db, current_request_id
from markx.core.paging import more
from markx.notifications import order_email
from markx.notifications.models import Outbox
from markx.ops import checks, refused, service
from markx.ops.schemas import AlertOut, JobOut, NewsByEmailOut, OpsStatusOut, OutboxCountOut
from markx.orders import crowd
from markx.worker.models import ScheduledJob

public_router = APIRouter(tags=["health"])
admin_router = APIRouter(prefix="/admin/ops", tags=["admin: operations"])
# Counts and job names only, no personal data: every staff role that finds
# orders may read it (super administrator, operations, support, finance).
OpsReader = Annotated[Principal, Depends(require_staff(StaffCapability.FIND_ORDERS))]

# The fastest job runs every minute; five quiet minutes means no worker.
WORKER_LATE_AFTER = timedelta(minutes=5)


@public_router.get("/app-links", tags=["meta"])
def apps_of_this_site(db: Db) -> dict[str, list[str]]:
    """Which apps may open this site as their own (D-204). The web app makes of it what Android reads,
    `/.well-known/assetlinks.json`."""
    return settings_store.own_apps(settings_store.get_text(db, "app.trusted")) or {}


_DOOR = (
    '<!doctype html><html lang="am"><head><meta charset="utf-8"><meta name="viewport" '
    'content="width=device-width"><meta http-equiv="refresh" content="5"><title>{brand}</title></head>'
    '<body><p lang="am">{am}</p><p lang="en">{en}</p></body></html>'
).format(
    brand=html.escape(BRAND),
    am=crowd.DOOR["am"],
    en=crowd.DOOR["en"],
)


@public_router.get("/door", include_in_schema=False)
def at_the_front_door(request: Request) -> Response:
    """The front door (nginx) sends somebody here whom it would turn away, with a mark that it alone can
    put on a request: they are counted, and read when it goes on (D-208)."""
    if request.headers.get("x-markx-door") != "1":
        raise NotFound("not_found", "Not Found")
    refused.count(request, refused.DOOR)
    headers = {"Retry-After": "5"}
    if "text/html" in request.headers.get("accept", ""):
        return HTMLResponse(_DOOR, status_code=429, headers=headers)
    return JSONResponse(
        error_body(
            "rate_limited", "Too many requests. Please wait and try again.", current_request_id(),
            {"retry_after_seconds": 5},
        ),
        status_code=429, headers=headers,
    )  # fmt: skip


@public_router.post("/website/hung", include_in_schema=False, status_code=204)
def website_hung(request: Request) -> None:
    """One process of the website hung and was ended (`apps/web/deploy/processes.mjs`, D-211). The front
    door lets nobody from outside ask here; the watch makes an alarm of it when it happens again."""
    if request.headers.get("x-markx-website") != "1":
        raise NotFound("not_found", "Not Found")
    ratelimit.hit(checks.WEBSITE_HUNG, 1_000_000, timedelta(hours=1))


@public_router.get("/healthz/worker")
def worker_health(db: Db) -> JSONResponse:
    """503 when no scheduled job has started for five minutes: the worker is
    down or stuck (F.12; P2: "an outage alerts the founder"). Point the
    outside uptime monitor here as well as at `/healthz`."""
    last = db.scalar(select(func.max(ScheduledJob.last_started_at)))
    now = datetime.now(UTC)
    if last is None or now - last > WORKER_LATE_AFTER:
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "worker": "late",
                     "last_job_started_at": last.isoformat() if last else None},
        )  # fmt: skip
    return JSONResponse(
        content={"status": "ok", "worker": "up", "last_job_started_at": last.isoformat()}
    )


@admin_router.get("/status", response_model=OpsStatusOut)
def ops_status(staff: OpsReader, db: Db) -> OpsStatusOut:
    """What is wrong now, and the machinery behind it."""
    jobs = [
        JobOut(
            name=job.name,
            next_run_at=job.next_run_at,
            last_started_at=job.last_started_at,
            last_succeeded_at=job.last_succeeded_at,
            last_result=job.last_result,
            consecutive_failures=job.consecutive_failures,
            last_error=(job.last_error or None) and job.last_error[:300],
        )
        for job in db.scalars(select(ScheduledJob).order_by(ScheduledJob.name))
    ]
    outbox = [
        OutboxCountOut(topic=topic, status=status, count=count)
        for topic, status, count in db.execute(
            select(Outbox.topic, Outbox.status, func.count())
            .where(Outbox.status != "done")
            .group_by(Outbox.topic, Outbox.status)
            .order_by(Outbox.topic, Outbox.status)
        ).all()
    ]
    return OpsStatusOut(
        open_alerts=[AlertOut.model_validate(a) for a in service.open_alerts(db)],
        jobs=jobs,
        outbox=outbox,
        notices=server_notices(),
        news_by_email=(
            NewsByEmailOut.model_validate(order_email.news(db, datetime.now(UTC)))
            if get_config().email_on
            else None
        ),
    )


def server_notices() -> list[str]:
    """What this server is set to do that the status screen must say every
    time, as codes the web app words in the page's language (D-111)."""
    notices: list[str] = []
    if get_config().bot_check_off:
        # PROVISIONAL (P-111-1): the founder's launch without the bot check.
        notices.append("bot_check_off")
    return notices


@admin_router.get("/alerts", response_model=list[AlertOut])
def recent_alerts(staff: OpsReader, db: Db, limit: Annotated[int, more()] = 50) -> list[AlertOut]:
    return [AlertOut.model_validate(a) for a in service.recent_alerts(db, limit=limit)]
